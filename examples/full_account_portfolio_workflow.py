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
       portfolio built in step 3, through the Markets API's add-target-positions route.

Nothing here is mocked: step 1 performs a signed Binance account read, steps 2–3 hit the market-cap
source and run real DataNodes, and step 4 persists real target-position rows.

────────────────────────────────────────────────────────────────────────────────────────────────────
Prerequisites (all real, all required — the script will fail fast with guidance if any is missing):

  * Authenticate:                       `mainsequence login`
  * Migrate the schema first. This example verifies it and never migrates:
      - PROJECT tables (the spot account detail, the asset-characteristics sidecar, the market-cap
        series and the trade-time bars) come from the `src.migrations:migration` provider. Local
        development applies it with
            `metatables --local migrations upgrade --provider src.migrations:migration`
        and hosted environments are migrated by the deployment workflow's migration Job.
      - DYNAMIC interpolation table: the project-owned `InterpolatedPrices` storage derived from the
        trade-time bars MetaTable UID. Locally, prepare it with
            `binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d`
        In hosted environments the deployment workflow's migration Job registers it once a committed
        revision creates that environment's table.
      - ms-markets tables (Account, holdings, target positions, Portfolio, AssetCategory,
        CurrencySpot, ...): owned and migrated by the ms-markets deployment, and reached only
        through its Markets API (ms-markets ADR 0047). The process needs `MARKETS_API_URL` locally,
        or a workload whose workflow grants view on the MainSequenceMarkets branch, and its User
        in the Markets `MARKETS_REGISTRY_WRITERS` constant for the registries it writes.
    Everything runs under your active namespace (`MSM_AUTO_REGISTER_NAMESPACE`).
  * Provide the Binance API key with `--api-key` and type the secret at the prompt (or pipe it on
    stdin with `--api-secret-stdin`). The script validates both against Binance and stores them in
    the account's detail row as application-encrypted columns (ADR 0021); the process must be able
    to read the `BINANCE_CONNECTORS_DATA_KEY` Secret. Nothing is read from environment variables.
    The key only needs **read** permission ("Enable Reading"); the snapshot is read-only.
  * Have bars for the universe at the chosen frequency. The portfolio run drives the upstream DataNode
    graph, but the bar **storage table** must already be migrated/attached so its market-data uid
    resolves. If you have never run bars, run them once for the category, e.g.:
        `run-bars-datanode ohlc --ticker BTC/USDT --frequency-id 1d`

Run it (it first verifies that the project and interpolation tables are registered):
    python examples/full_account_portfolio_workflow.py --api-key <KEY>
    python examples/full_account_portfolio_workflow.py --api-key <KEY> --skip-schema-check
    python examples/full_account_portfolio_workflow.py --api-key <KEY> --top-n 20 --quote-asset USDT --frequency-id 1d
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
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
from src.account.services import BinanceCredentials, register_binance_account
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
MIGRATION_GUIDANCE = (
    "In local development, run `metatables --local migrations upgrade --provider "
    "src.migrations:migration`; hosted environments are migrated by the deployment workflow's "
    "migration Job."
)

# Stamped onto every row this example creates so they are easy to find / clean up later.
WORKFLOW_SOURCE = "examples/full_account_portfolio_workflow.py"


def _print_section(title: str) -> None:
    print(f"\n{'=' * 92}\n{title}\n{'=' * 92}")


def _print_kv(label: str, value: Any) -> None:
    print(f"   {label:<32} {value}")


def _model_table_name(model: type[Any]) -> str:
    table = getattr(model, "__table__", None)
    if table is not None and getattr(table, "name", None) not in (None, ""):
        return str(table.name)
    table_name = getattr(model, "__tablename__", None)
    if table_name not in (None, ""):
        return str(table_name)
    raise RuntimeError(f"Cannot resolve SQL table name for {model!r}.")


def _registered_physical_tables(
    table_names: list[str],
    *,
    lookup_label: str,
) -> set[str]:
    from metatables import MetaTable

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
        _model_table_name(model) for model in models if _model_table_name(model) not in registered
    ]
    if missing:
        raise RuntimeError(
            f"These Binance project tables are not registered: {', '.join(missing)}. "
            f"{MIGRATION_GUIDANCE}"
        )


def _verify_interpolated_prices_schema(*, frequency_id: str) -> None:
    """Verify the dynamic ``InterpolatedPrices`` storage for the bar source, without writes."""
    from src.portfolios.interpolated_prices_setup import (
        prepare_interpolated_prices_schema,
    )

    _print_section("Step 0c — Verify the interpolated-prices storage")
    result = prepare_interpolated_prices_schema(
        frequency_id=frequency_id,
        check_only=True,
        emit=print,
    )
    _print_kv("source bars table", result.source_table_name)
    _print_kv("source bars uid", result.source_table_uid)
    _print_kv("source bars cadence", result.source_cadence)
    _print_kv("interpolated table", result.interpolated_table_name)
    _print_kv("interpolated table uid", result.interpolated_table_uid)


def verify_example_schema(*, frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID) -> None:
    """Verify that the **project** tables this example writes are registered.

    The example never authors or applies a migration. It checks the catalog for ONLY the tables this
    spot workflow writes to:
        * spot account detail        (acct_spot)     — step 1
        * asset-characteristics      (asset_char)    — step 2 (spot registration always writes it)
        * return-anchored market cap (mktcap)        — step 3
        * trade-time bars            (barstrd_<freq>)— step 3 prices  →  TRADE bars only, NO klines
    The ``src.migrations:migration`` history creates them. Locally, apply it with
    ``metatables --local migrations upgrade --provider src.migrations:migration``; hosted
    environments are migrated by the deployment workflow's migration Job.

    IMPORTANT — this covers **project** tables only. The ms-markets-owned account/portfolio tables
    are migrated by the ms-markets deployment and reached through its Markets API.
    """

    from src.account.binance_account_details import BinanceSpotAccountDetails
    from src.assets.binance_asset_characteristics import (
        BinanceAssetCharacteristicsTable,
    )
    from src.data_nodes.binance_bars_storage import trade_time_bars_storage
    from src.portfolios.market_cap_series import BinanceMarketCapStorage

    frequency_id = normalize_market_cap_portfolio_frequency(frequency_id)
    _print_section("Step 0a — Verify the project tables are registered")

    # Exactly the project tables this SPOT example writes — trade-time bars ONLY (no klines), spot
    # account ONLY (no futures).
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
    _assert_project_tables_registered(models)
    _print_kv("project tables registered", "yes")


def _runtime_models(frequency_id: str) -> list[Any]:
    """The connector's own tables the four steps touch, attached up front.

    The markets runtime is process-global and single-shot, so every own table the workflow needs is
    attached together. Markets registries and the Markets tables this example publishes into
    (accounts, holdings, assets, categories, calendars, portfolios, target positions) are reached
    through the Markets API (ms-markets ADR 0047); none of them is attached.
    """

    from src.account.binance_account_details import BinanceSpotAccountDetails
    from src.portfolios.market_cap_series import BinanceMarketCapStorage

    return [
        BinanceSpotAccountDetails,  # project: spot account detail sidecar (step 1)
        BinanceMarketCapStorage,  # project: mktcap series (step 3)
    ]


def start_example_runtime(*, frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID) -> Any:
    """Select the Markets API and attach the connector's own tables for the whole workflow.

    Every listed table must already exist: this example never migrates; it verifies the Binance
    project tables. The ms-markets tables are the Markets deployment's and are reached through
    the Markets API.
    """

    from src.assets.msm_runtime import create_portfolio_markets_runtime

    try:
        return create_portfolio_markets_runtime(models=_runtime_models(frequency_id))
    except Exception as exc:
        raise RuntimeError(
            "Failed to attach the connector's runtime. If you passed --skip-schema-check, ensure "
            f"the Binance project tables are migrated: {MIGRATION_GUIDANCE} Original error: {exc}"
        ) from exc


def run_full_account_portfolio_workflow(
    *,
    credentials: BinanceCredentials,
    top_n: int = DEFAULT_TOP_N,
    quote_asset: str = DEFAULT_QUOTE_ASSET,
    frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    account_name: str | None = None,
    is_paper: bool = False,
    verify_schema: bool = True,
) -> dict[str, Any]:
    """Run the full account → portfolio → target-position workflow and return its key outputs."""

    frequency_id = normalize_market_cap_portfolio_frequency(frequency_id)
    _print_section("Binance full account + portfolio workflow")
    _print_kv("asset class", f"{SPOT_ASSET_CLASS} (Binance spot)")
    _print_kv("top-N market cap", top_n)
    _print_kv("quote asset", quote_asset)
    _print_kv("portfolio frequency", frequency_id)

    # ── Step 0a (default; skip with --skip-schema-check): verify the project tables ──────────────
    # The attach below fails if these tables aren't registered; this names the missing ones first.
    if verify_schema:
        verify_example_schema(frequency_id=frequency_id)

    # ── Step 0b: select the Markets API and attach the own tables for the whole workflow ─────────
    # The runtime is process-global + single-shot, so every own table the four steps touch is
    # attached up front; the building blocks in steps 1-4 reuse this one runtime.
    _print_section("Step 0 — Attach the markets runtime")
    runtime = start_example_runtime(frequency_id=frequency_id)
    _print_kv("runtime attached", "yes")
    _print_kv("meta tables attached", len(runtime.meta_tables))

    if verify_schema:
        # Dynamic interpolation depends on the canonical source bars MetaTable UID, which resolves
        # only after the runtime has attached the migrated bars storage class.
        _verify_interpolated_prices_schema(frequency_id=frequency_id)

    # ── Step 1: snapshot the spot account ────────────────────────────────────────────────────────
    # The credentials are validated against Binance and stored encrypted in the account's detail
    # row (ADR 0021). They are never returned or printed; only the key's fingerprint-derived account
    # identity is surfaced.
    _print_section("Step 1 — Snapshot the Binance spot account")
    print(f"   Reading spot balances with {credentials} ...")
    registration = register_binance_account(
        account_family=BINANCE_SPOT_ACCOUNT_FAMILY,
        credentials=credentials,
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
    _print_section(f"Step 3 — Build the top-{top_n} market-cap portfolio (updates the DataNodes)")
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
    # The Markets API's add-target-positions route writes one target-position snapshot for the
    # account (ms-markets ADR 0047): it derives the allocation model, the account target allocation
    # and the position set from the account, and persists the exposure rows. We declare exactly one
    # target position: 100% (weight_notional_exposure = 1.0) to the portfolio.
    _print_section("Step 4 — Target position: route 100% of the account to the portfolio")

    from msm.client import API_PREFIX

    from src.markets_api import markets_client

    workflow_time = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    _print_kv("target position timestamp", workflow_time.isoformat())
    snapshot = markets_client().request(
        "POST",
        f"{API_PREFIX}/account/{registration.account_uid}/add-target-positions/",
        json={
            "target_positions_date": workflow_time.isoformat(),
            "overwrite": True,
            "positions": [
                {
                    "target_type": "portfolio",
                    "target_uid": str(build_result.portfolio_uid),
                    "portfolio_uid": str(build_result.portfolio_uid),
                    # 100% of the account's exposure → this portfolio
                    "weight_notional_exposure": 1.0,
                    "metadata_json": {
                        "role": "core",
                        "weight_pct": 100,
                        "source": WORKFLOW_SOURCE,
                    },
                }
            ],
        },
    )
    positions = list((snapshot or {}).get("positions") or [])
    _print_kv("position set uid", (snapshot or {}).get("position_set_uid"))
    _print_kv("target-position rows persisted", len(positions))
    _print_kv("exposure routed to portfolio", "100% (weight_notional_exposure=1.0)")

    # ── Summary ──────────────────────────────────────────────────────────────────────────────────
    _print_section("Workflow complete ✅")
    _print_kv("account", registration.account_unique_identifier)
    _print_kv("category", category_unique_identifier)
    _print_kv("portfolio", build_result.portfolio_unique_identifier)
    _print_kv("position set", (snapshot or {}).get("position_set_uid"))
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
        "position_set_uid": (snapshot or {}).get("position_set_uid"),
        "target_positions": positions,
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
        "--api-key",
        required=True,
        help="Binance API key of the spot account to snapshot; the secret is prompted for.",
    )
    parser.add_argument(
        "--api-secret-stdin",
        action="store_true",
        help="Read the Binance API secret from standard input instead of prompting.",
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
        "--skip-schema-check",
        action="store_true",
        help=(
            "Skip verifying that the project tables and the interpolated-prices storage are "
            "registered. The example never migrates: local development runs `metatables --local "
            "migrations upgrade --provider src.migrations:migration`, and hosted environments are "
            "migrated by the deployment workflow's migration Job."
        ),
    )
    args = parser.parse_args()

    if args.api_secret_stdin:
        api_secret = sys.stdin.readline().rstrip("\r\n")
    else:
        import getpass

        api_secret = getpass.getpass("Binance API secret: ")

    run_full_account_portfolio_workflow(
        credentials=BinanceCredentials(api_key=args.api_key, api_secret=api_secret),
        top_n=args.top_n,
        quote_asset=args.quote_asset,
        frequency_id=args.frequency_id,
        account_name=args.account_name,
        is_paper=args.paper,
        verify_schema=not args.skip_schema_check,
    )


if __name__ == "__main__":
    main()
