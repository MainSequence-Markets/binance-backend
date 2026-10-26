from __future__ import annotations

import argparse
import sys

from ..account import (
    BINANCE_SPOT_ACCOUNT_FAMILY,
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY,
)
from ..categories.market_cap import (
    USDM_FUTURE_ASSET_CLASS as CATEGORY_USDM_FUTURE_ASSET_CLASS,
)
from ..categories.market_cap import (
    TopMarketCapAssetCategoryRequest,
    create_top_market_cap_asset_category,
)
from ..registration.single_asset import (
    COINM_FUTURE_ASSET_CLASS,
    OPTION_ASSET_CLASS,
    USDM_DELIVERY_FUTURE_ASSET_CLASS,
    SingleAssetRegistrationRequest,
    run_single_asset_registration,
)
from ..registration.single_asset import (
    SPOT_ASSET_CLASS as SINGLE_SPOT_ASSET_CLASS,
)
from ..registration.single_asset import (
    USDM_FUTURE_ASSET_CLASS as SINGLE_USDM_FUTURE_ASSET_CLASS,
)
from ..registration.top_market_cap import (
    SPOT_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS,
    TopMarketCapRegistrationRequest,
    run_top_market_cap_registration,
)
from .bar_configurations import configure_bar_configuration_commands
from .bars_datanode import (
    SPOT_ASSET_CLASS as BARS_SPOT_ASSET_CLASS,
)
from .bars_datanode import (
    USDM_FUTURE_ASSET_CLASS as BARS_USDM_FUTURE_ASSET_CLASS,
)
from .bars_datanode import (
    OhlcBarsDatanodeRunRequest,
    run_ohlc_bars_datanode,
)
from .portfolio_resources import (
    configure_portfolio_resource_commands,
    configure_rebalance_commands,
    configure_signal_job_commands,
)
from .universe import (
    configure_action_parser as configure_universe_action_parser,
)
from .universe import (
    configure_create_parser as configure_universe_create_parser,
)
from .universe import (
    configure_delete_parser as configure_universe_delete_parser,
)
from .universe import (
    configure_get_parser as configure_universe_get_parser,
)
from .universe import (
    configure_list_parser as configure_universe_list_parser,
)
from .universe import (
    configure_market_cap_datanode_parser,
)
from .universe import (
    configure_run_parser as configure_universe_run_parser,
)
from .universe import (
    configure_update_parser as configure_universe_update_parser,
)
from .universe import run_lock_command as run_universe_lock_command
from .universe import run_unlock_command as run_universe_unlock_command
from .universe_source import (
    configure_create_parser as configure_source_create_parser,
)
from .universe_source import (
    configure_delete_parser as configure_source_delete_parser,
)
from .universe_source import (
    configure_get_parser as configure_source_get_parser,
)
from .universe_source import (
    configure_list_parser as configure_source_list_parser,
)
from .universe_source import (
    configure_preview_parser as configure_source_preview_parser,
)
from .universe_source import (
    configure_update_parser as configure_source_update_parser,
)


class CliError(Exception):
    def __init__(self, message: str, *, exit_code: int) -> None:
        super().__init__(message)
        self.exit_code = exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="binance-connectors",
        description="Command-line interface for Binance connector workflows.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    register_parser = subparsers.add_parser(
        "register-top-market-cap-assets",
        help=(
            "Register the top-N Binance spot or USD-M futures assets from the "
            "persisted market-cap workflow."
        ),
    )
    register_parser.add_argument(
        "--asset-class",
        choices=[SPOT_ASSET_CLASS, USDM_FUTURE_ASSET_CLASS],
        default=SPOT_ASSET_CLASS,
        help="Asset family to register.",
    )
    register_parser.add_argument(
        "--top-n",
        type=int,
        default=100,
        help="Number of market-cap symbols to consider before market-specific filtering.",
    )
    register_parser.add_argument(
        "--quote-asset",
        default="USDT",
        help="Quote asset used to restrict both spot pairs and USDM futures pairs.",
    )
    register_parser.add_argument(
        "--include-stablecoins",
        dest="exclude_stablecoins",
        action="store_false",
        default=True,
        help="Include stablecoin base assets in the selected market-cap universe.",
    )
    register_parser.add_argument(
        "--attach-pricing-details",
        action="store_true",
        help="Attach the connector-owned pricing configuration after asset creation.",
    )
    register_parser.add_argument(
        "--force-refresh-top-n-market-cap-state",
        action="store_true",
        help=(
            "Refresh the top-N market-cap state from Binance and overwrite the "
            "artifact before registration."
        ),
    )
    register_parser.set_defaults(handler=_run_register_top_market_cap_assets)

    single_register_parser = subparsers.add_parser(
        "register-asset",
        help="Register one Binance asset from the live exchange endpoint for the selected asset class.",
    )
    single_register_parser.add_argument(
        "--asset-class",
        required=True,
        choices=[
            SINGLE_SPOT_ASSET_CLASS,
            OPTION_ASSET_CLASS,
            SINGLE_USDM_FUTURE_ASSET_CLASS,
            USDM_DELIVERY_FUTURE_ASSET_CLASS,
            COINM_FUTURE_ASSET_CLASS,
        ],
        help="Asset family to register.",
    )
    single_register_parser.add_argument(
        "--symbol",
        required=True,
        help=(
            "Binance symbol for the target asset. Examples: BTC/USDT or BTCUSDT for spot, "
            "BTC-260327-100000-C for options, BTCUSDT_260626 for USD-M delivery futures, "
            "BTCUSD_PERP for COIN-M futures."
        ),
    )
    single_register_parser.add_argument(
        "--attach-pricing-details",
        action="store_true",
        help="Attach the connector-owned pricing configuration after asset creation.",
    )
    single_register_parser.set_defaults(handler=_run_register_asset)

    create_asset_category_parser = subparsers.add_parser(
        "create-asset-category",
        help="Create or replace reusable Binance asset categories.",
    )
    create_asset_category_subparsers = create_asset_category_parser.add_subparsers(
        dest="asset_category_command",
        required=True,
    )

    market_cap_category_parser = create_asset_category_subparsers.add_parser(
        "market-cap",
        help=(
            "Create or replace the exact top-N market-cap Binance futures AssetCategory "
            "for the requested quote asset."
        ),
    )
    market_cap_category_parser.add_argument(
        "--asset-class",
        choices=[CATEGORY_USDM_FUTURE_ASSET_CLASS],
        default=CATEGORY_USDM_FUTURE_ASSET_CLASS,
        help="Asset family used for the category workflow.",
    )
    market_cap_category_parser.add_argument(
        "--top-n",
        type=int,
        default=100,
        help="Number of market-cap symbols to consider before Binance futures filtering.",
    )
    market_cap_category_parser.add_argument(
        "--quote-asset",
        default="USDT",
        help="Quote asset used to build the futures universe and category identity.",
    )
    market_cap_category_parser.add_argument(
        "--include-stablecoins",
        dest="exclude_stablecoins",
        action="store_false",
        default=True,
        help="Include stablecoin base assets in the selected market-cap universe.",
    )
    market_cap_category_parser.add_argument(
        "--force-refresh-top-n-market-cap-state",
        action="store_true",
        help=(
            "Refresh the top-N market-cap state from Binance and overwrite the "
            "artifact before category creation."
        ),
    )
    market_cap_category_parser.set_defaults(handler=_run_create_market_cap_asset_category)

    bars_parser = subparsers.add_parser(
        "run-bars-datanode",
        help=("Run Binance bars DataNodes with explicit hash configuration and runtime scope."),
    )
    bars_subparsers = bars_parser.add_subparsers(dest="bars_command", required=True)

    ohlc_parser = bars_subparsers.add_parser(
        "ohlc",
        help=(
            "Run the Binance OHLC bars DataNode. Hash configuration stays on the command, while "
            "runtime scope is selected through --asset-category or --ticker."
        ),
    )
    ohlc_parser.add_argument(
        "--frequency-id",
        required=True,
        help="Hashed DataNode frequency configuration, for example 1d, 1h, or 5m.",
    )
    ohlc_parser.add_argument(
        "--asset-category",
        dest="asset_category_unique_identifier",
        help="Runtime scope by AssetCategory unique_identifier.",
    )
    ohlc_parser.add_argument(
        "--ticker",
        action="append",
        default=None,
        help=(
            "Runtime scope by registered asset ticker. Repeat the flag to resolve multiple "
            "tickers, for example --ticker BTC/USDT --ticker ETH/USDT."
        ),
    )
    ohlc_parser.add_argument(
        "--asset-class",
        choices=[BARS_SPOT_ASSET_CLASS, BARS_USDM_FUTURE_ASSET_CLASS],
        help=(
            "Runtime asset class used only together with --ticker resolution. "
            "Do not pass it with --asset-category."
        ),
    )
    ohlc_parser.set_defaults(handler=_run_ohlc_bars_datanode)

    account_parser = subparsers.add_parser(
        "account",
        help="Register Binance accounts and snapshot their holdings into ms-markets.",
    )
    account_subparsers = account_parser.add_subparsers(dest="account_command", required=True)

    account_register_parser = account_subparsers.add_parser(
        "register",
        help=(
            "Register one Binance account from its API key and secret and snapshot its holdings. "
            "The credentials are validated against Binance and stored encrypted in the account's "
            "detail row (ADR 0021); nothing is read from environment variables or shared Secrets. "
            "Prefer prompting for the secret: pass --api-key only and type the secret when asked, "
            "or pipe it on stdin with --api-secret-stdin, so it never reaches the shell history."
        ),
    )
    account_register_parser.add_argument(
        "--api-key",
        dest="api_key",
        required=True,
        metavar="KEY",
        help="Binance API key of the account to register.",
    )
    account_secret_group = account_register_parser.add_mutually_exclusive_group()
    account_secret_group.add_argument(
        "--api-secret",
        dest="api_secret",
        metavar="SECRET",
        help="Binance API secret. Visible in the process list and shell history; prefer a prompt.",
    )
    account_secret_group.add_argument(
        "--api-secret-stdin",
        dest="api_secret_stdin",
        action="store_true",
        help="Read the Binance API secret from standard input (first line).",
    )
    account_register_parser.add_argument(
        "--account-name",
        dest="account_name",
        default=None,
        help="Display name of the account; defaults to its unique identifier.",
    )
    account_register_parser.add_argument(
        "--account-family",
        choices=[BINANCE_SPOT_ACCOUNT_FAMILY, BINANCE_USDM_FUTURES_ACCOUNT_FAMILY],
        default=BINANCE_SPOT_ACCOUNT_FAMILY,
        help="Binance account family to read.",
    )
    account_register_parser.add_argument(
        "--is-paper",
        action="store_true",
        help="Mark the registered account as a paper account.",
    )
    account_register_parser.set_defaults(handler=_run_account_register)

    source_parser = subparsers.add_parser(
        "universe-source",
        help="Configure provider-backed base-currency Universe sources.",
    )
    source_commands = source_parser.add_subparsers(dest="universe_source_command", required=True)
    configure_source_list_parser(source_commands.add_parser("list"))
    configure_source_get_parser(source_commands.add_parser("get"))
    configure_source_create_parser(source_commands.add_parser("create"))
    configure_source_update_parser(source_commands.add_parser("update"))
    configure_source_delete_parser(source_commands.add_parser("delete"))
    configure_source_preview_parser(source_commands.add_parser("preview"))

    universe_parser = subparsers.add_parser(
        "universe",
        help="Create and operate registered Asset Universes.",
    )
    universe_commands = universe_parser.add_subparsers(dest="universe_command", required=True)
    configure_universe_list_parser(universe_commands.add_parser("list"))
    configure_universe_get_parser(universe_commands.add_parser("get"))
    configure_universe_create_parser(universe_commands.add_parser("create"))
    configure_universe_update_parser(universe_commands.add_parser("update"))
    configure_universe_action_parser(
        universe_commands.add_parser("lock"), handler=run_universe_lock_command
    )
    configure_universe_action_parser(
        universe_commands.add_parser("unlock"), handler=run_universe_unlock_command
    )
    configure_universe_delete_parser(universe_commands.add_parser("delete"))
    configure_universe_run_parser(universe_commands.add_parser("run"))

    configure_market_cap_datanode_parser(
        subparsers.add_parser(
            "run-market-cap-datanode",
            help="Run observed market-cap publication for one Asset Universe.",
        )
    )

    configure_bar_configuration_commands(subparsers)
    configure_signal_job_commands(subparsers)
    configure_rebalance_commands(subparsers)

    portfolio_parser = subparsers.add_parser(
        "portfolio",
        help="Manage durable Universe-backed portfolios and legacy category builds.",
    )
    portfolio_subparsers = portfolio_parser.add_subparsers(dest="portfolio_command", required=True)
    configure_portfolio_resource_commands(portfolio_subparsers)

    prepare_prices_help = (
        "Create, migrate, and verify the dynamic ms-markets portfolio price storage in the "
        "local MetaTables runtime. Hosted environments are migrated by the deployment "
        "workflow's migration Job."
    )
    portfolio_prepare_prices_parser = portfolio_subparsers.add_parser(
        "prepare-interpolated-prices",
        help=prepare_prices_help,
        description=prepare_prices_help,
    )
    portfolio_prepare_prices_parser.add_argument(
        "--frequency-id",
        default="1d",
        help="Bar cadence used as the portfolio valuation source (default: 1d).",
    )
    portfolio_prepare_prices_parser.add_argument(
        "--revision-message",
        default=None,
        help="Optional Alembic revision message when a new dynamic table revision is required.",
    )
    portfolio_prepare_prices_parser.add_argument(
        "--check-only",
        action="store_true",
        help=(
            "Verify source and dynamic storage registration in the selected environment without "
            "writes or migrations."
        ),
    )
    portfolio_prepare_prices_parser.set_defaults(handler=_run_prepare_interpolated_prices)

    move_series_help = (
        "Copy the history of signal and portfolio configurations still on the ms-markets core "
        "tables into this connector's instances, switch them over and register their Markets "
        "catalog rows, with the shared ms-markets series moves (ADR 0047). With --rollback, move "
        "configurations on the instances back to the core tables. Without --execute it only "
        "reads and counts."
    )
    portfolio_move_series_parser = portfolio_subparsers.add_parser(
        "move-series",
        help=move_series_help,
        description=move_series_help,
    )
    portfolio_move_series_parser.add_argument(
        "--signal-configuration-uid",
        action="append",
        default=None,
        help="Move only this signal configuration (repeatable; default: every one on core tables).",
    )
    portfolio_move_series_parser.add_argument(
        "--portfolio-configuration-uid",
        action="append",
        default=None,
        help=(
            "Move only this portfolio configuration (repeatable; default: every one on core "
            "tables)."
        ),
    )
    portfolio_move_series_parser.add_argument(
        "--execute",
        action="store_true",
        help="Copy, switch and register. Without it the command is a dry run.",
    )
    portfolio_move_series_parser.add_argument(
        "--rollback",
        action="store_true",
        help=(
            "Move the selected (default: every) configuration on this connector's instances back: "
            "copy their new rows into the core tables, remove each portfolio's Markets catalog "
            "row (PortfolioDatasets.unregister), clear the moved signals' bindings "
            "(unregister_signal) and switch them to the core tables. Needs Writer on "
            "mainsequence.markets."
        ),
    )
    portfolio_move_series_parser.set_defaults(handler=_run_portfolio_move_series)

    portfolio_market_cap_parser = portfolio_subparsers.add_parser(
        "market-cap",
        help="Build + run a market-cap-weighted portfolio for a Binance market-cap AssetCategory.",
    )
    portfolio_market_cap_parser.add_argument(
        "--asset-category",
        dest="asset_category_unique_identifier",
        required=True,
        help="Market-cap AssetCategory unique_identifier, e.g. BINANCE__TOP_100_MCAP.",
    )
    portfolio_market_cap_parser.add_argument(
        "--frequency-id",
        default="1d",
        help="Bar cadence used for prices and the market-cap series (default: 1d).",
    )
    portfolio_market_cap_parser.add_argument(
        "--top-n",
        dest="num_top_assets",
        type=int,
        default=100,
        help="Restrict the universe to the top-N assets by market cap (default: 100).",
    )
    portfolio_market_cap_parser.add_argument(
        "--quote-asset",
        default="USDT",
        help="Quote asset used to derive source price pairs from category base assets (default: USDT).",
    )
    portfolio_market_cap_parser.set_defaults(handler=_run_create_market_cap_portfolio)

    portfolio_mkcap_parser = portfolio_subparsers.add_parser(
        "mkcap",
        help="Create the market-cap category if missing, then build its portfolio (e.g. `mkcap top_50`).",
    )
    portfolio_mkcap_parser.add_argument(
        "spec",
        help="Universe spec: top_<N>, e.g. top_50 (top 50 by market cap).",
    )
    portfolio_mkcap_parser.add_argument(
        "--asset-class",
        choices=["spot", "usdm-future"],
        default="spot",
        help="Asset class for the universe (default: spot).",
    )
    portfolio_mkcap_parser.add_argument(
        "--quote-asset",
        default="USDT",
        help="Quote asset for the market-cap category (default: USDT).",
    )
    portfolio_mkcap_parser.add_argument(
        "--frequency-id",
        default="1d",
        help="Bar cadence for prices and the market-cap series (default: 1d).",
    )
    portfolio_mkcap_parser.add_argument(
        "--include-stablecoins",
        dest="exclude_stablecoins",
        action="store_false",
        default=True,
        help="Include stablecoin base assets when creating the market-cap category.",
    )
    portfolio_mkcap_parser.add_argument(
        "--refresh",
        action="store_true",
        help="Force re-running top-N registration even if the category already exists.",
    )
    portfolio_mkcap_parser.set_defaults(handler=_run_portfolio_mkcap)

    migrations_parser = subparsers.add_parser(
        "migrations",
        help="Project migration helpers (scoped, named revisions).",
    )
    migrations_subparsers = migrations_parser.add_subparsers(
        dest="migrations_command", required=True
    )

    migrations_revision_parser = migrations_subparsers.add_parser(
        "revision",
        help="Generate a scoped, named Alembic revision for a subset of project tables.",
    )
    migrations_revision_parser.add_argument(
        "--scope",
        action="append",
        default=[],
        help=(
            "Scope group(s): assets, accounts, portfolio, universes, market-cap, funding, "
            "portfolio-accounting, portfolio-configurations, bars, bars:<freq> (trade-time bars, "
            "e.g. bars:1d), bars:kline:<freq>, bars:imbalance, all. "
            "Comma-separated or repeatable."
        ),
    )
    migrations_revision_parser.add_argument(
        "--table",
        action="append",
        default=[],
        help=(
            "Explicit table __markets_base_identifier__ or resolved __metatable_identifier__ to include "
            "(e.g. BinanceMarketCapTS). Repeatable."
        ),
    )
    migrations_revision_parser.add_argument(
        "--name",
        default=None,
        help="Revision name (Alembic message). Defaults to the joined scope.",
    )
    migrations_revision_parser.add_argument(
        "--rev-id",
        default=None,
        help="Explicit Alembic revision id.",
    )
    migrations_revision_parser.add_argument(
        "--no-autogenerate",
        action="store_true",
        help="Create an empty revision instead of autogenerating from the scoped tables.",
    )
    migrations_revision_parser.add_argument(
        "--local",
        action="store_true",
        help=(
            "Autogenerate against the laptop's running local MetaTables API "
            "(`metatables serve --local`, started from any checkout) instead of the selected "
            "environment."
        ),
    )
    migrations_revision_parser.set_defaults(handler=_run_migrations_revision)

    return parser


def _run_register_top_market_cap_assets(args: argparse.Namespace) -> int:
    request = TopMarketCapRegistrationRequest(
        asset_class=args.asset_class,
        top_n=args.top_n,
        quote_asset=args.quote_asset,
        exclude_stablecoins=args.exclude_stablecoins,
        attach_pricing_details=args.attach_pricing_details,
        force_refresh_top_n_market_cap_state=args.force_refresh_top_n_market_cap_state,
    )
    try:
        run_top_market_cap_registration(request=request)
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc
    return 0


def _run_register_asset(args: argparse.Namespace) -> int:
    request = SingleAssetRegistrationRequest(
        asset_class=args.asset_class,
        symbol=args.symbol,
        attach_pricing_details=args.attach_pricing_details,
    )
    try:
        run_single_asset_registration(request=request)
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc
    return 0


def _run_create_market_cap_asset_category(args: argparse.Namespace) -> int:
    request = TopMarketCapAssetCategoryRequest(
        asset_class=args.asset_class,
        top_n=args.top_n,
        quote_asset=args.quote_asset,
        exclude_stablecoins=args.exclude_stablecoins,
        force_refresh_top_n_market_cap_state=args.force_refresh_top_n_market_cap_state,
    )
    try:
        create_top_market_cap_asset_category(request=request)
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc
    return 0


def _run_ohlc_bars_datanode(args: argparse.Namespace) -> int:
    request = OhlcBarsDatanodeRunRequest(
        frequency_id=args.frequency_id,
        asset_category_unique_identifier=args.asset_category_unique_identifier,
        tickers=tuple(args.ticker or ()),
        asset_class=args.asset_class,
    )
    try:
        run_ohlc_bars_datanode(request=request)
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc
    return 0


def _read_api_secret(args: argparse.Namespace) -> str:
    """The API secret from the flag, stdin or an interactive prompt; never from the environment."""

    import getpass
    import sys

    if args.api_secret is not None:
        return args.api_secret
    if args.api_secret_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    if not sys.stdin.isatty():
        raise CliError(
            "No Binance API secret: pass --api-secret-stdin when stdin is not a terminal.",
            exit_code=2,
        )
    return getpass.getpass("Binance API secret: ")


def _cli_acting_user_uid() -> str | None:
    """The person running this command, as the SDK session knows them; None when unknown.

    Recorded on the stored credentials (ADR 0021), not used to authorize anything.
    """

    try:
        from mainsequence.client import User

        return str(User.get_logged_user().uid)
    except Exception:
        return None


def _run_account_register(args: argparse.Namespace) -> int:
    from ..account.services import BinanceCredentials, register_binance_account

    try:
        credentials = BinanceCredentials(api_key=args.api_key, api_secret=_read_api_secret(args))
        result = register_binance_account(
            account_family=args.account_family,
            credentials=credentials,
            account_name=args.account_name,
            is_paper=args.is_paper,
            acting_user_uid=_cli_acting_user_uid(),
        )
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc

    # Never print the API key/secret; only the fingerprint-derived identity.
    print(
        f"Registered account {result.account_unique_identifier} "
        f"(uid={result.account_uid}, family={result.account_family}, "
        f"detail={result.detail_table}, holdings_rows={result.holdings_rows})"
    )
    return 0


def _run_create_market_cap_portfolio(args: argparse.Namespace) -> int:
    from ..portfolios.builder import build_market_cap_portfolio

    try:
        result = build_market_cap_portfolio(
            args.asset_category_unique_identifier,
            frequency_id=args.frequency_id,
            num_top_assets=args.num_top_assets,
            quote_asset=args.quote_asset,
            emit=print,
        )
    except (RuntimeError, ValueError) as exc:
        raise CliError(str(exc), exit_code=2) from exc

    print(
        f"Built portfolio {result.portfolio_unique_identifier} "
        f"(uid={result.portfolio_uid}, assets={result.asset_count}, frequency={result.frequency_id})"
    )
    return 0


def _run_prepare_interpolated_prices(args: argparse.Namespace) -> int:
    from ..portfolios.interpolated_prices_setup import (
        prepare_interpolated_prices_schema,
    )

    try:
        result = prepare_interpolated_prices_schema(
            frequency_id=args.frequency_id,
            revision_message=args.revision_message,
            check_only=args.check_only,
            emit=print,
        )
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc

    verb = "Verified" if args.check_only else "Prepared"
    print(
        f"{verb} {result.interpolated_table_name} "
        f"(uid={result.interpolated_table_uid}, source={result.source_table_name}, "
        f"source_uid={result.source_table_uid}, cadence={result.source_cadence})"
    )
    return 0


def _run_portfolio_move_series(args: argparse.Namespace) -> int:
    import json

    from ..portfolios.series_cutover import move_series

    report = move_series(
        signal_configuration_uids=args.signal_configuration_uid,
        portfolio_configuration_uids=args.portfolio_configuration_uid,
        dry_run=not args.execute,
        rollback=args.rollback,
        emit=print,
    )
    print(json.dumps(report.summary(), default=str, indent=2, sort_keys=True))
    return 1 if args.execute and report.pending else 0


def _run_portfolio_mkcap(args: argparse.Namespace) -> int:
    import re

    from ..portfolios.flow import create_market_cap_portfolio_full

    match = re.fullmatch(r"top_?(\d+)", str(args.spec).strip().lower())
    if not match:
        raise CliError(f"Invalid spec {args.spec!r}; expected top_<N>, e.g. top_50.", exit_code=2)
    top_n = int(match.group(1))

    try:
        result = create_market_cap_portfolio_full(
            asset_class=args.asset_class,
            top_n=top_n,
            quote_asset=args.quote_asset,
            frequency_id=args.frequency_id,
            exclude_stablecoins=args.exclude_stablecoins,
            refresh=args.refresh,
            emit=print,
        )
    except (RuntimeError, ValueError) as exc:
        raise CliError(str(exc), exit_code=2) from exc

    print(
        f"Built portfolio {result.portfolio_unique_identifier} "
        f"(uid={result.portfolio_uid}, category={result.asset_category_unique_identifier}, "
        f"assets={result.asset_count}, frequency={result.frequency_id})"
    )
    return 0


def _run_migrations_revision(args: argparse.Namespace) -> int:
    from ..migrations import scopes

    selection = [part for token in args.scope for part in token.split(",")]
    selection.extend(args.table)
    if not selection:
        selection = ["all"]

    try:
        models = scopes.resolve_scope(selection)
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc

    if args.local:
        from metatables import configure_local_client

        configure_local_client()

    # `metatables migrations revision` resolves a provider reference to an object (not a factory),
    # so stash the scoped provider in this same process and point --provider at it.
    scopes.active_scoped_provider = scopes.build_scoped_provider(models)
    name = args.name or "_".join(selection)

    from metatables.cli.migrations import revision as metatables_revision

    metatables_revision(
        message=name,
        autogenerate=not args.no_autogenerate,
        provider="src.migrations.scopes:active_scoped_provider",
        rev_id=args.rev_id,
        head="head",
        timeout=None,
        ttl_seconds=900,
        sqlalchemy_url=None,
        json_output=False,
    )
    model_names = [
        str(getattr(model, "__markets_base_identifier__", model.__metatable_identifier__))
        for model in models
    ]
    print(
        f"Generated revision {name!r} scoped to {len(models)} table(s): " + ", ".join(model_names)
    )
    return 0


def _print_cli_error(message: str) -> None:
    lines = message.rstrip().splitlines() or ["Unknown error."]
    print(f"error: {lines[0]}", file=sys.stderr)
    for line in lines[1:]:
        print(line, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = args.handler
    try:
        return handler(args)
    except CliError as exc:
        _print_cli_error(str(exc))
        return exc.exit_code
    except RuntimeError as exc:
        _print_cli_error(str(exc))
        return 1
    except Exception as exc:
        _print_cli_error(f"{exc.__class__.__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
