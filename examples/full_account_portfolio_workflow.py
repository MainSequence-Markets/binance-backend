"""End-to-end Binance account → market-cap portfolio → account target-position workflow.

This is a **real, no-mock** walkthrough of the `binance-connectors` library. It chains the four building
blocks the project exposes into one runnable script so you can see how they fit together and copy/extend
the pieces you need:

    1. Snapshot a **spot** Binance account (real signed read of your balances) and register it +
       its holdings in MainSequence.                       -> src.account.services.register_binance_account
    2. Create the **top-N market-cap** spot `AssetCategory` (and register the assets it needs).
                                                            -> src.registration.top_market_cap
    3. Build a **market-cap-weighted portfolio** for that category and run its DataNode graph
       (bars -> market-cap series -> MarketCap signal -> weights -> NAV).
                                                            -> src.portfolios.builder.build_market_cap_portfolio
    4. Publish an **account target position** that routes **100% of the account's exposure** to the
       portfolio built in step 3, using the ms-markets target-allocation ("plan") workflow
       (AccountAllocationModel -> AccountTargetAllocation -> PositionSet -> TargetPositions DataNode).

Nothing here is mocked: step 1 performs a signed Binance account read, steps 2–3 hit the market-cap
source and run real DataNodes, and step 4 persists real target-position rows.

────────────────────────────────────────────────────────────────────────────────────────────────────
Prerequisites (all real, all required — the script will fail fast with guidance if any is missing):

  * Authenticate:                       `mainsequence login`
  * Migrate the tables, in two parts (they have two different owners):
      - PROJECT tables — the spot account detail, the asset-characteristics sidecar, the market-cap
        series, and the trade-time bars. These are made + applied automatically by default
        (idempotent — checks for the exact example revision name, creates it when absent, then
        upgrades to head; pass `--skip-setup` to skip), or do it by hand:
            `binance-connectors migrations revision \
                 --table BinanceSpotAccountDetails --table BinanceAssetCharacteristics \
                 --table BinanceMarketCapTS --table binance_1d_trade_bars \
                 --name "full account portfolio example (acct_spot, asset_char, mktcap, barstrd)"`
            `mainsequence migrations upgrade head --provider src.migrations:migration`
      - DYNAMIC interpolation table — the project-owned `InterpolatedPrices` storage derived from
        the runtime-bound trade-time bars MetaTable UID. Default setup applies this provider after
        the project tables are migrated and the runtime has attached the bars storage:
            `mainsequence migrations upgrade \
                 --provider src.portfolios.interpolated_prices_migration:migration head`
        Setup checks for the exact source UID-specific interpolation revision name, creates it when
        absent, upgrades it, and then verifies that one dynamic storage table is registered.
      - ms-markets tables (Account, AccountTargetAllocation, PositionSet, TargetPositionsStorage,
        Portfolio, AssetCategory, CurrencySpot, …): prerequisites, not part of this example. If they
        are missing, runtime attachment fails before any workflow rows are published.
    Everything runs under your active namespace (`MSM_AUTO_REGISTER_NAMESPACE`).
  * Provide Binance API credentials as MainSequence **secrets** (never CLI flags, never env vars):
        - `BINANCE_API_KEY`     (the public key — read by `register_binance_account`)
        - `BINANCE_API_SECRET`  (the signing secret — read by `resolve_api_secret`, never logged)
    The key only needs **read** permission ("Enable Reading"); the snapshot is read-only.
  * Have bars for the universe at the chosen frequency. The portfolio run drives the upstream DataNode
    graph, but the bar **storage table** must already be migrated/attached so its market-data uid
    resolves. If you have never run bars, run them once for the category, e.g.:
        `run-bars-datanode ohlc --ticker BTC/USDT --frequency-id 1d`

Run it (the project-table migration runs by default and verifies upgraded catalog state):
    python examples/full_account_portfolio_workflow.py
    python examples/full_account_portfolio_workflow.py --skip-setup   # tables already migrated
    python examples/full_account_portfolio_workflow.py --top-n 20 --quote-asset USDT --frequency-id 1d
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

# Make `import src...` work when the file is run directly as a script (not just `python -m`).
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if __package__ in {None, ""}:
    if str(_PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(_PROJECT_ROOT))

# Do not force a namespace from the example. Project models use the project namespace by default;
# callers may explicitly override it with MSM_AUTO_REGISTER_NAMESPACE before running the script.
EXAMPLE_NAMESPACE_ENV = "MSM_AUTO_REGISTER_NAMESPACE"

from src.account import BINANCE_SPOT_ACCOUNT_FAMILY
from src.account.services import register_binance_account
from src.market_universe import build_top_market_cap_asset_category_unique_identifier
from src.portfolios.builder import (
    build_market_cap_portfolio,
    normalize_market_cap_portfolio_frequency,
)
from src.portfolios.config import DEFAULT_PORTFOLIO_FREQUENCY_ID
from src.portfolios.flow import resolve_category_asset_identifiers
from src.registration.top_market_cap import (
    SPOT_ASSET_CLASS,
    TopMarketCapRegistrationRequest,
    run_top_market_cap_registration,
)

# Defaults for the walkthrough — override on the CLI.
DEFAULT_TOP_N = 20
DEFAULT_QUOTE_ASSET = "USDT"
PROJECT_TABLE_REVISION_MESSAGE = (
    "full account portfolio example (acct_spot, asset_char, mktcap, barstrd)"
)

# Stamped onto every row this example creates so they are easy to find / clean up later.
WORKFLOW_SOURCE = "examples/full_account_portfolio_workflow.py"


def _print_section(title: str) -> None:
    print(f"\n{'=' * 92}\n{title}\n{'=' * 92}")


def _print_kv(label: str, value: Any) -> None:
    print(f"   {label:<32} {value}")


def _command_env() -> dict[str, str]:
    env = os.environ.copy()
    paths = [str(_PROJECT_ROOT), str(_PROJECT_ROOT / "src")]
    existing_pythonpath = env.get("PYTHONPATH")
    if existing_pythonpath:
        paths.append(existing_pythonpath)
    env["PYTHONPATH"] = os.pathsep.join(paths)
    return env


def _run_command(
    args: list[str],
    *,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, *args]
    _print_kv("command", " ".join(command))
    command_env = _command_env()
    if env:
        command_env.update(env)
    result = subprocess.run(
        command,
        cwd=_PROJECT_ROOT,
        env=command_env,
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.returncode != 0:
        raise SetupCommandError(
            returncode=result.returncode,
            command=command,
            output=result.stdout or "<no output captured>",
        )
    return result


class SetupCommandError(RuntimeError):
    """Subprocess setup command failed with captured output."""

    def __init__(
        self,
        *,
        returncode: int,
        command: list[str],
        output: str,
    ) -> None:
        self.returncode = returncode
        self.command = command
        self.output = output
        displayed_output = output
        if len(displayed_output) > 12_000:
            displayed_output = (
                "... output truncated to last 12000 characters ...\n"
                + displayed_output[-12_000:]
            )
        super().__init__(
            "Subprocess failed while running setup command.\n"
            f"Exit code: {returncode}\n"
            f"Command: {' '.join(command)}\n"
            "Captured output:\n"
            f"{displayed_output}"
        )


def _model_table_name(model: type[Any]) -> str:
    table = getattr(model, "__table__", None)
    if table is not None and getattr(table, "name", None) not in (None, ""):
        return str(table.name)
    table_name = getattr(model, "__tablename__", None)
    if table_name not in (None, ""):
        return str(table_name)
    raise RuntimeError(f"Cannot resolve SQL table name for {model!r}.")


def _project_versions_dir() -> Path:
    from mainsequence.meta_tables.migrations import namespace_version_slug
    from src.migrations import PROJECT_METATABLE_NAMESPACE

    return (
        _PROJECT_ROOT
        / "src"
        / "migrations"
        / "versions"
        / namespace_version_slug(PROJECT_METATABLE_NAMESPACE)
    )


def _alembic_revision_message(path: Path) -> str | None:
    try:
        first_line = path.read_text(encoding="utf-8").splitlines()[0]
    except (OSError, IndexError, UnicodeDecodeError):
        return None
    if not first_line.startswith('"""'):
        return None
    message = first_line.removeprefix('"""').strip()
    return message or None


def _revision_message_exists(message: str, *, versions_dir: Path | None = None) -> bool:
    directory = versions_dir or _project_versions_dir()
    if not directory.exists():
        return False

    for path in sorted(directory.glob("*.py")):
        if path.name == "__init__.py":
            continue
        if _alembic_revision_message(path) == message:
            return True
    return False


def _revision_contains_table(table_name: str, *, versions_dir: Path | None = None) -> bool:
    directory = versions_dir or _project_versions_dir()
    if not directory.exists():
        return False

    for path in sorted(directory.glob("*.py")):
        if path.name == "__init__.py":
            continue
        try:
            if table_name in path.read_text(encoding="utf-8"):
                return True
        except (OSError, UnicodeDecodeError):
            continue
    return False


def _registered_physical_tables(
    table_names: list[str],
    *,
    lookup_label: str,
) -> set[str]:
    from mainsequence.client import MetaTable

    registered: set[str] = set()
    for table_name in table_names:
        matches = MetaTable.filter_by_body(
            physical_table_name__in=[table_name],
            management_mode="platform_managed",
            limit=100,
            offset=0,
        )
        if len(matches) > 1:
            raise RuntimeError(
                f"Ambiguous {lookup_label} MetaTable lookup for "
                f"{table_name!r}: {[getattr(match, 'uid', None) for match in matches]!r}."
            )
        if matches:
            registered.add(table_name)
    return registered


def _registered_project_tables(models: list[type[Any]]) -> set[str]:
    return _registered_physical_tables(
        [_model_table_name(model) for model in models],
        lookup_label="project",
    )


def _assert_project_tables_registered(models: list[type[Any]]) -> None:
    registered = _registered_project_tables(models)
    missing = [
        _model_table_name(model)
        for model in models
        if _model_table_name(model) not in registered
    ]
    if missing:
        raise RuntimeError(
            "Project-table migration upgrade completed, but these Binance project tables are still "
            f"not registered: {', '.join(missing)}"
        )


def _project_revision_args(
    *,
    models: list[type[Any]],
    revision_message: str | None,
    rev_id: str | None = None,
    autogenerate: bool = True,
) -> list[str]:
    message = revision_message or PROJECT_TABLE_REVISION_MESSAGE
    revision_args = [
        "-m",
        "src.cli.main",
        "migrations",
        "revision",
        "--name",
        message,
    ]
    if rev_id is not None:
        revision_args.extend(["--rev-id", rev_id])
    if not autogenerate:
        revision_args.append("--no-autogenerate")
    for model in models:
        revision_args.extend(["--table", str(model.__metatable_identifier__)])
    return revision_args


def _missing_alembic_revision_id(output: str) -> str | None:
    match = re.search(r"Can't locate revision identified by '([^']+)'", output)
    return match.group(1) if match else None


def _ensure_local_project_alembic_revision_chain(models: list[type[Any]]) -> None:
    """Dynamically create empty local revisions for backend-stamped missing IDs."""

    current_args = [
        "-m",
        "mainsequence",
        "migrations",
        "current",
        "--provider",
        "src.migrations:migration",
    ]
    for _ in range(3):
        try:
            _run_command(current_args)
            return
        except SetupCommandError as exc:
            missing_revision_id = _missing_alembic_revision_id(exc.output)
            if missing_revision_id is None:
                raise
            _print_kv("missing local Alembic revision", missing_revision_id)
            _run_command(
                _project_revision_args(
                    models=models,
                    revision_message=(
                        f"local baseline for existing revision {missing_revision_id}"
                    ),
                    rev_id=missing_revision_id,
                    autogenerate=False,
                )
            )
            _print_kv("created local baseline revision", missing_revision_id)

    raise RuntimeError(
        "Could not reconcile local Alembic revision files with the backend version table."
    )


def _ensure_project_revision_exists(
    *,
    models: list[type[Any]],
    revision_message: str | None,
) -> None:
    message = revision_message or PROJECT_TABLE_REVISION_MESSAGE
    if _revision_message_exists(message):
        _print_kv("revision exists", message)
        return

    revision_args = _project_revision_args(
        models=models,
        revision_message=revision_message,
    )
    _run_command(revision_args)
    _print_kv(
        "revision requested",
        message,
    )


def _interpolated_prices_revision_message(
    *,
    revision_message: str | None,
    storage_table_name: str,
) -> str:
    table_suffix = storage_table_name.rsplit("_", 1)[-1]
    return (
        f"{revision_message} interpolated prices"
        if revision_message
        else f"full account portfolio interpolated prices {table_suffix}"
    )


def _prepare_interpolated_prices_schema(
    *,
    frequency_id: str,
    revision_message: str | None,
) -> None:
    """Create + apply the dynamic ``InterpolatedPrices`` storage for the bar source."""

    from src.data_nodes.binance_bars_storage import trade_time_bars_storage
    from src.portfolios.prices import resolve_bars_table_uid
    from src.portfolios.interpolated_prices_schema import (
        DYNAMIC_MIGRATION_PROVIDER,
        configured_binance_interpolated_prices_storage,
        dynamic_provider_env,
        find_interpolated_prices_storage_for_source,
        repair_source_cadence_metadata,
        source_time_index_meta_table_uid,
    )
    from mainsequence.client.metatables import TimeIndexMetaTable

    frequency_id = normalize_market_cap_portfolio_frequency(frequency_id)
    _print_section("Step 0c — Make + apply the interpolated-prices migration")

    source_storage = trade_time_bars_storage(frequency_id)
    source_table_name = _model_table_name(source_storage)
    source_uid = resolve_bars_table_uid(frequency_id)
    try:
        source_meta_table = TimeIndexMetaTable.get_by_uid(source_uid)
    except Exception as exc:
        raise RuntimeError(
            "Trade-time bars MetaTable UID was resolved from the attached runtime, but "
            f"the backend row could not be loaded by uid={source_uid!r}. Cannot derive "
            "the dynamic InterpolatedPrices storage."
        ) from exc

    expected_cadence = str(getattr(source_storage, "__cadence__", frequency_id))
    source_meta_table, source_cadence, source_cadence_repaired = (
        repair_source_cadence_metadata(
            source_meta_table,
            expected_cadence=expected_cadence,
        )
    )
    source_uid = source_time_index_meta_table_uid(source_meta_table)
    storage_table = configured_binance_interpolated_prices_storage(
        source_time_index_meta_table_uid=source_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=frequency_id,
    )
    provider_env = dynamic_provider_env(
        source_time_index_meta_table_uid=source_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=frequency_id,
    )

    _print_kv("source bars table", source_table_name)
    _print_kv("source bars uid", source_uid)
    _print_kv("source bars cadence", source_cadence)
    _print_kv("source cadence repaired", source_cadence_repaired)
    _print_kv("dynamic provider", DYNAMIC_MIGRATION_PROVIDER)
    _print_kv("interpolated table", storage_table.__table__.name)

    upgrade_args = [
        "-m",
        "mainsequence",
        "migrations",
        "upgrade",
        "--provider",
        DYNAMIC_MIGRATION_PROVIDER,
        "head",
    ]

    message = _interpolated_prices_revision_message(
        revision_message=revision_message,
        storage_table_name=storage_table.__table__.name,
    )
    _, existing = find_interpolated_prices_storage_for_source(
        source_time_index_meta_table_uid=source_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=frequency_id,
    )
    if existing is not None:
        _print_kv("dynamic table already registered", getattr(existing, "uid", None))
    elif _revision_contains_table(storage_table.__table__.name):
        _print_kv("dynamic revision contains table", storage_table.__table__.name)
    else:
        _run_command(
            [
                "-m",
                "mainsequence",
                "migrations",
                "revision",
                "--provider",
                DYNAMIC_MIGRATION_PROVIDER,
                "--autogenerate",
                "-m",
                message,
            ],
            env=provider_env,
        )
        _print_kv("dynamic revision requested", message)

    _run_command(upgrade_args, env=provider_env)
    _, existing = find_interpolated_prices_storage_for_source(
        source_time_index_meta_table_uid=source_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=frequency_id,
    )
    if existing is None:
        raise RuntimeError(
            "Dynamic InterpolatedPrices table is still not registered after upgrade: "
            f"{storage_table.__table__.name}"
        )
    _print_kv("interpolated table uid", existing.uid)
    _print_kv("interpolated physical table", getattr(existing, "physical_table_name", None))


def setup_example_schema(
    *,
    frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    revision_message: str | None = None,
) -> None:
    """Create + apply the **project-table** migration this example needs.

    This is what default setup runs. It ensures the example's named Alembic revision exists, then
    upgrades it. The revision covers ONLY the tables this spot workflow actually writes to:
        * spot account detail        (acct_spot)     — step 1
        * asset-characteristics      (asset_char)    — step 2 (spot registration always writes it)
        * return-anchored market cap (mktcap)        — step 3
        * trade-time bars            (barstrd_<freq>)— step 3 prices  →  TRADE bars only, NO klines
    It deliberately does NOT create the kline bars table or the futures-account table — neither is used
    by this spot example. Then it upgrades to head, reusing the project's scoped-revision wrapper
    (`src.migrations.scopes`) so the revision chains into the same version history as
    `binance-connectors migrations revision`.

    IMPORTANT — this covers **project** tables only. The ms-markets-owned account/portfolio tables
    are prerequisites. This example does not migrate them and fails during runtime attachment if they
    are missing.
    """

    from src.account.binance_account_details import BinanceSpotAccountDetails
    from src.assets.binance_asset_characteristics import (
        BinanceAssetCharacteristicsTable,
    )
    from src.data_nodes.binance_bars_storage import trade_time_bars_storage
    from src.portfolios.market_cap_series import BinanceMarketCapStorage

    frequency_id = normalize_market_cap_portfolio_frequency(frequency_id)
    _print_section("Step 0a — Make + apply the project-table migration revision")

    # Exactly the project tables this SPOT example writes — trade-time bars ONLY (no klines), spot
    # account ONLY (no futures). Keep this list direct so setup cannot drift into unrelated account
    # or bar table families.
    models = [
        BinanceSpotAccountDetails,  # step 1 — spot account detail (acct_spot)
        BinanceAssetCharacteristicsTable,  # step 2 — spot registration writes characteristics (asset_char)
        BinanceMarketCapStorage,  # step 3 — return-anchored market-cap series (mktcap)
        trade_time_bars_storage(
            frequency_id
        ),  # step 3 — trade-time bars the portfolio reads (barstrd)
    ]
    _print_kv("project tables", ", ".join(_model_table_name(m) for m in models))
    _print_kv("namespace", os.environ.get(EXAMPLE_NAMESPACE_ENV, ""))
    _ensure_local_project_alembic_revision_chain(models)
    upgrade_args = [
        "-m",
        "mainsequence",
        "migrations",
        "upgrade",
        "--provider",
        "src.migrations:migration",
        "head",
    ]

    _ensure_project_revision_exists(
        models=models,
        revision_message=revision_message,
    )

    _run_command(upgrade_args)

    _assert_project_tables_registered(models)
    _print_kv("upgraded to", "head")
    print(
        "   NOTE: ms-markets account/portfolio tables are not migrated by this example. "
        "They are assumed to exist and runtime attachment fails if they are missing."
    )


# Every ms-markets MetaTable the four steps touch, resolved by name (same style as the ms-markets full
# example's ACCOUNT_WORKFLOW_RUNTIME_MODELS). The spot-pair and project tables don't resolve by these
# short names, so _runtime_models() appends them by class.
_MARKETS_RUNTIME_MODELS = [
    "AssetType",
    "Asset",
    "AssetCategory",
    "AssetCategoryMembership",
    "Calendar",
    "CalendarDate",
    "CalendarSession",
    "IndexType",
    "Index",
    "AccountAllocationModel",
    "AccountGroup",
    "Account",
    "AccountHoldingsSet",
    "AccountTargetAllocation",
    "PositionSet",
    "AccountHoldingsStorage",
    "TargetPositionsStorage",
    "Portfolio",
    "SignalMetadata",
    "RebalanceStrategyMetadata",
    "ExternalPricesStorage",
    "PortfolioWeightsStorage",
    "SignalWeightsStorage",
    "PortfoliosStorage",
]


def _runtime_models(frequency_id: str) -> list[Any]:
    """Every MetaTable the four steps touch — ms-markets tables (by name) + spot/project tables (by class).

    The markets runtime is process-global and single-shot, and the SDK raises if a later step needs a
    table the active runtime lacks, so the whole workflow's tables must be attached together up front
    (this is exactly what the ms-markets full example does). The building blocks in steps 1-4 then reuse
    this one runtime instead of each attaching a narrower, conflicting one.
    """

    from msm.api.assets import CurrencySpot

    from src.account.binance_account_details import BinanceSpotAccountDetails
    from src.assets.binance_asset_characteristics import (
        BinanceAssetCharacteristicsTable,
    )
    from src.data_nodes.binance_bars_storage import trade_time_bars_storage
    from src.portfolios.market_cap_series import BinanceMarketCapStorage

    return [
        *_MARKETS_RUNTIME_MODELS,
        *CurrencySpot.__required_tables__,  # spot-pair detail table (step 2 registration)
        BinanceSpotAccountDetails,  # project: spot account detail sidecar (step 1)
        BinanceAssetCharacteristicsTable,  # project: asset_char (written by spot registration)
        BinanceMarketCapStorage,  # project: mktcap series (step 3)
        trade_time_bars_storage(
            frequency_id
        ),  # project: trade-time bars / prices (step 3)
    ]


def start_example_runtime(*, frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID) -> Any:
    """Attach the single comprehensive markets runtime for the whole workflow (ms-markets-style).

    Uses ``msm_portfolios.start_engine`` (the portfolio bootstrap) so the portfolio-engine tables
    resolve alongside the account/asset tables. Every listed table must already exist: this example
    prepares only the Binance project tables and treats ms-markets tables as prerequisites.
    """

    import msm_portfolios

    try:
        return msm_portfolios.start_engine(models=_runtime_models(frequency_id))
    except Exception as exc:
        raise RuntimeError(
            "Failed to attach the markets runtime. This example only prepares Binance "
            "project-owned tables; ms-markets account/portfolio tables are prerequisites and are "
            "not migrated here. Run the ms-markets migration/setup path first. If you passed "
            "--skip-setup, also ensure the Binance project tables are already migrated. "
            f"Original error: {exc}"
        ) from exc


def run_full_account_portfolio_workflow(
    *,
    top_n: int = DEFAULT_TOP_N,
    quote_asset: str = DEFAULT_QUOTE_ASSET,
    frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    account_name: str | None = None,
    is_paper: bool = False,
    setup: bool = True,
    revision_message: str | None = None,
) -> dict[str, Any]:
    """Run the full account → portfolio → target-position workflow and return its key outputs."""

    frequency_id = normalize_market_cap_portfolio_frequency(frequency_id)
    _print_section("Binance full account + portfolio workflow")
    _print_kv("asset class", f"{SPOT_ASSET_CLASS} (Binance spot)")
    _print_kv("top-N market cap", top_n)
    _print_kv("quote asset", quote_asset)
    _print_kv("portfolio frequency", frequency_id)

    # ── Step 0a (default; skip with --skip-setup): make + apply the project-table migration ───────
    # MUST run before the runtime attach below — the attach fails if these tables aren't registered.
    if setup:
        setup_example_schema(
            frequency_id=frequency_id, revision_message=revision_message
        )

    # ── Step 0b: attach ONE comprehensive markets runtime for the whole workflow ─────────────────
    # Like the ms-markets full example, attach every table the four steps touch up front (the runtime
    # is process-global + single-shot). The building blocks in steps 1-4 reuse this one runtime.
    _print_section("Step 0 — Attach the markets runtime")
    runtime = start_example_runtime(frequency_id=frequency_id)
    _print_kv("runtime attached", "yes")
    _print_kv("meta tables attached", len(runtime.meta_tables))

    if setup:
        # Dynamic interpolation depends on the canonical source bars MetaTable UID, which exists only
        # after the runtime has attached the migrated bars storage class.
        _prepare_interpolated_prices_schema(
            frequency_id=frequency_id,
            revision_message=revision_message,
        )

    # ── Step 1: snapshot the spot account ────────────────────────────────────────────────────────
    # Omitting api_key makes register_binance_account read BINANCE_API_KEY from the platform Secret
    # store. The signing secret is resolved + used inside the service and is never returned, printed,
    # or stored. We only ever surface the key's fingerprint-derived account identity.
    _print_section("Step 1 — Snapshot the Binance spot account")
    print("   Reading spot balances using the BINANCE_API_KEY platform secret ...")
    registration = register_binance_account(
        account_family=BINANCE_SPOT_ACCOUNT_FAMILY,
        account_name=account_name or "Binance Spot — full workflow example",
        is_paper=is_paper,
    )
    _print_kv("account unique_identifier", registration.account_unique_identifier)
    _print_kv("account uid", registration.account_uid)
    _print_kv("detail table", registration.detail_table)
    _print_kv("holdings rows snapshotted", registration.holdings_rows)

    # ── Step 2: create the top-N market-cap category ─────────────────────────────────────────────
    # This registers the top-N assets (creating only what's missing) and creates/syncs the market-cap
    # AssetCategory that the portfolio universe is drawn from. The registration narrates its own plan;
    # we indent it under this step.
    _print_section(f"Step 2 — Create the top-{top_n} market-cap category")
    category_unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=top_n,
    )
    _print_kv("category unique_identifier", category_unique_identifier)
    run_top_market_cap_registration(
        TopMarketCapRegistrationRequest(
            asset_class=SPOT_ASSET_CLASS,
            top_n=top_n,
            quote_asset=quote_asset,
        ),
        emit=lambda line: print(f"      {line}"),
    )

    # Resolve the category's members so we can hand the exact universe to the portfolio builder.
    members = resolve_category_asset_identifiers(
        category_unique_identifier, asset_class=SPOT_ASSET_CLASS
    )
    if not members:
        raise RuntimeError(
            f"Category {category_unique_identifier!r} has no members after registration — no Binance "
            f"{quote_asset} spot pairs matched the top-{top_n} market-cap universe."
        )
    _print_kv("category members resolved", len(members))
    print(f"      e.g. {', '.join(members[:5])}{' …' if len(members) > 5 else ''}")

    # ── Step 3: build the market-cap portfolio (runs the DataNode graph) ─────────────────────────
    # build_market_cap_portfolio first updates the real 1d Binance bars producer, then publishes the
    # return-anchored market-cap series and runs the ms-markets signal/portfolio graph. It fails before
    # entering the portfolio graph if the source bars or market-cap series are empty.
    _print_section(
        f"Step 3 — Build the top-{top_n} market-cap portfolio (updates the DataNodes)"
    )
    build_result = build_market_cap_portfolio(
        category_unique_identifier,
        frequency_id=frequency_id,
        num_top_assets=top_n,
        quote_asset=quote_asset,
        asset_identifiers=members,
        emit=lambda line: print(f"      {line}"),
    )
    _print_kv("portfolio unique_identifier", build_result.portfolio_unique_identifier)
    _print_kv("portfolio uid", build_result.portfolio_uid)
    _print_kv("assets in portfolio", build_result.asset_count)
    _print_kv("portfolio frequency", build_result.frequency_id)

    # ── Step 4: account target position — 100% of exposure to the portfolio ──────────────────────
    # This is the ms-markets target-allocation ("plan") workflow:
    #   AccountAllocationModel  – a reusable, named allocation policy
    #   AccountTargetAllocation – binds that policy to THIS account
    #   PositionSet             – one timestamped set of target positions for that allocation
    #   TargetPositions DataNode – persists the actual exposure rows
    # We declare exactly one target position: 100% (weight_notional_exposure = 1.0) to the portfolio.
    _print_section(
        "Step 4 — Target position: route 100% of the account to the portfolio"
    )

    # ms-markets account/target APIs are imported here (deferred) so the module imports offline.
    from msm.api.accounts import (
        AccountAllocationModel,
        AccountTargetAllocation,
        PositionSet,
    )
    from msm.data_nodes.accounts import TargetPositions
    from msm.data_nodes.accounts.constants import TARGET_TYPE_PORTFOLIO
    from msm.services import build_target_positions_frame

    workflow_time = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    _print_kv("target position timestamp", workflow_time.isoformat())

    allocation_model = AccountAllocationModel.upsert(
        allocation_model_name=f"Binance Top-{top_n} Market-Cap — full allocation",
        allocation_model_description=(
            f"Routes the account's full exposure to {build_result.portfolio_unique_identifier} "
            f"(a top-{top_n} market-cap portfolio)."
        ),
        metadata_json={
            "source": WORKFLOW_SOURCE,
            "universe_top_n": top_n,
            "exposure_weight": 1.0,
        },
    )
    _print_kv("allocation model uid", allocation_model.uid)

    target_allocation = AccountTargetAllocation.upsert(
        unique_identifier=f"{registration.account_unique_identifier}__MKTCAP_TARGET",
        display_name=f"{registration.account_unique_identifier} → top-{top_n} market cap",
        account_uid=registration.account_uid,
        account_allocation_model_uid=allocation_model.uid,
        is_active=True,
        source=WORKFLOW_SOURCE,
        metadata_json={"account_identifier": registration.account_unique_identifier},
    )
    _print_kv("target allocation uid", target_allocation.uid)

    position_set = PositionSet.upsert(
        account_target_allocation_uid=target_allocation.uid,
        position_set_time=workflow_time,
        source=WORKFLOW_SOURCE,
        metadata_json={"account_identifier": registration.account_unique_identifier},
    )
    _print_kv("position set uid", position_set.uid)

    # The single 100% target: a portfolio target with full notional weight.
    target_positions = [
        {
            "target_type": TARGET_TYPE_PORTFOLIO,
            "portfolio_uid": build_result.portfolio_uid,
            "weight_notional_exposure": 1.0,  # 100% of the account's exposure → this portfolio
            "metadata_json": {"role": "core", "weight_pct": 100},
        }
    ]
    target_positions_frame = build_target_positions_frame(
        target_positions_date=workflow_time,
        position_set_uid=position_set.uid,
        positions=target_positions,
    )

    target_positions_node = TargetPositions(config=TargetPositions.default_config())
    target_positions_node.set_frame(target_positions_frame)
    error_on_update, persisted_frame = target_positions_node.run(
        debug_mode=True,
        force_update=True,
    )
    if error_on_update:
        raise RuntimeError(
            "TargetPositions update failed; inspect the DataNode run logs above."
        )
    _print_kv("target-position rows persisted", len(persisted_frame))
    _print_kv("exposure routed to portfolio", "100% (weight_notional_exposure=1.0)")

    # ── Summary ──────────────────────────────────────────────────────────────────────────────────
    _print_section("Workflow complete ✅")
    _print_kv("account", registration.account_unique_identifier)
    _print_kv("category", category_unique_identifier)
    _print_kv("portfolio", build_result.portfolio_unique_identifier)
    _print_kv("target allocation", target_allocation.unique_identifier)
    print(
        f"\n   The account {registration.account_unique_identifier!r} now targets 100% of its exposure "
        f"to the\n   top-{top_n} market-cap portfolio {build_result.portfolio_unique_identifier!r}."
    )

    return {
        "runtime_meta_table_count": len(runtime.meta_tables),
        "account_registration": registration,
        "category_unique_identifier": category_unique_identifier,
        "category_members": members,
        "portfolio_build_result": build_result,
        "allocation_model_uid": str(allocation_model.uid),
        "target_allocation_uid": str(target_allocation.uid),
        "position_set_uid": str(position_set.uid),
        "target_positions_frame": persisted_frame,
        "workflow_time": workflow_time,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Run the full Binance account → market-cap portfolio → account target-position workflow "
            "(real, no mocking)."
        ),
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=DEFAULT_TOP_N,
        help=f"Number of top market-cap assets in the category/portfolio (default: {DEFAULT_TOP_N}).",
    )
    parser.add_argument(
        "--quote-asset",
        default=DEFAULT_QUOTE_ASSET,
        help=f"Quote asset for the spot universe (default: {DEFAULT_QUOTE_ASSET}).",
    )
    parser.add_argument(
        "--frequency-id",
        default=DEFAULT_PORTFOLIO_FREQUENCY_ID,
        help=(
            "Bar cadence used for the market-cap series and the portfolio prices "
            f"(default: {DEFAULT_PORTFOLIO_FREQUENCY_ID})."
        ),
    )
    parser.add_argument(
        "--account-name",
        default=None,
        help="Friendly name for the registered Account row (defaults to a descriptive name).",
    )
    parser.add_argument(
        "--paper",
        action="store_true",
        help="Mark the registered Account row as a paper account.",
    )
    parser.add_argument(
        "--skip-setup",
        action="store_true",
        help=(
            "Skip the project-table migration step. By default the example makes + applies the scoped "
            "revision for its project tables, then verifies catalog registration. Pass this only when "
            "you know the project tables are already migrated. ms-markets account/portfolio tables are "
            "prerequisites and are not migrated by this example."
        ),
    )
    parser.add_argument(
        "--revision-message",
        default=None,
        help="Optional Alembic message for the --setup revision (defaults to a descriptive name).",
    )
    args = parser.parse_args()

    run_full_account_portfolio_workflow(
        top_n=args.top_n,
        quote_asset=args.quote_asset,
        frequency_id=args.frequency_id,
        account_name=args.account_name,
        is_paper=args.paper,
        setup=not args.skip_setup,
        revision_message=args.revision_message,
    )


if __name__ == "__main__":
    main()
