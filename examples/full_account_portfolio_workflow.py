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
      - ms-markets tables (Account, AccountTargetAllocation, PositionSet, TargetPositionsStorage,
        Portfolio, AssetCategory, CurrencySpot, ...): owned and migrated by the ms-markets
        deployment. If they are missing, runtime attachment fails before any workflow rows are
        published.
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
    are migrated by the ms-markets deployment; runtime attachment fails if they are missing.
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
        trade_time_bars_storage(frequency_id),  # project: trade-time bars / prices (step 3)
    ]


def start_example_runtime(*, frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID) -> Any:
    """Attach the single comprehensive markets runtime for the whole workflow (ms-markets-style).

    Uses ``msm_portfolios.start_engine`` (the portfolio bootstrap) so the portfolio-engine tables
    resolve alongside the account/asset tables. Every listed table must already exist: this example
    never migrates; it verifies the Binance project tables and treats ms-markets tables as
    prerequisites.
    """

    import msm_portfolios

    try:
        return msm_portfolios.start_engine(models=_runtime_models(frequency_id))
    except Exception as exc:
        raise RuntimeError(
            "Failed to attach the markets runtime. The ms-markets account/portfolio tables are "
            "owned and migrated by the ms-markets deployment and must already exist. If you "
            "passed --skip-schema-check, also ensure the Binance project tables are migrated: "
            f"{MIGRATION_GUIDANCE} Original error: {exc}"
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

    # ── Step 0b: attach ONE comprehensive markets runtime for the whole workflow ─────────────────
    # Like the ms-markets full example, attach every table the four steps touch up front (the runtime
    # is process-global + single-shot). The building blocks in steps 1-4 reuse this one runtime.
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
    # This is the ms-markets target-allocation ("plan") workflow:
    #   AccountAllocationModel  – a reusable, named allocation policy
    #   AccountTargetAllocation – binds that policy to THIS account
    #   PositionSet             – one timestamped set of target positions for that allocation
    #   TargetPositions DataNode – persists the actual exposure rows
    # We declare exactly one target position: 100% (weight_notional_exposure = 1.0) to the portfolio.
    _print_section("Step 4 — Target position: route 100% of the account to the portfolio")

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
    error_on_update, persisted_frame = target_positions_node.run()
    if error_on_update:
        raise RuntimeError("TargetPositions update failed; inspect the DataNode run logs above.")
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
