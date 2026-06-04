from __future__ import annotations

import argparse
import sys

from ..categories.market_cap import (
    TopMarketCapAssetCategoryRequest,
    USDM_FUTURE_ASSET_CLASS as CATEGORY_USDM_FUTURE_ASSET_CLASS,
    create_top_market_cap_asset_category,
)
from .bars_datanode import (
    OhlcBarsDatanodeRunRequest,
    SPOT_ASSET_CLASS as BARS_SPOT_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS as BARS_USDM_FUTURE_ASSET_CLASS,
    run_ohlc_bars_datanode,
)
from ..registration.single_asset import (
    COINM_FUTURE_ASSET_CLASS,
    OPTION_ASSET_CLASS,
    SPOT_ASSET_CLASS as SINGLE_SPOT_ASSET_CLASS,
    SingleAssetRegistrationRequest,
    USDM_DELIVERY_FUTURE_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS as SINGLE_USDM_FUTURE_ASSET_CLASS,
    run_single_asset_registration,
)
from ..account import (
    BINANCE_SPOT_ACCOUNT_FAMILY,
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY,
)
from ..registration.top_market_cap import (
    SPOT_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS,
    TopMarketCapRegistrationRequest,
    run_top_market_cap_registration,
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
        help=(
            "Run Binance bars DataNodes with explicit hash configuration and runtime scope."
        ),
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
    ohlc_parser.add_argument(
        "--force-update",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Force one DataNode update cycle even if no new range is detected.",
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
            "Register one or more Binance accounts from API keys and snapshot holdings. "
            "API keys may be passed with --api-key or default to the BINANCE_API_KEY MainSequence "
            "secret. The API secret is never passed as a flag — it is read from the environment "
            "(BINANCE_API_SECRET or BINANCE_API_SECRET__<fingerprint>) or the BINANCE_API_SECRET "
            "MainSequence secret."
        ),
    )
    account_register_parser.add_argument(
        "--api-key",
        dest="api_keys",
        action="append",
        metavar="KEY",
        help=(
            "Binance API key. Repeat the flag to register multiple accounts. "
            "If omitted, defaults to the BINANCE_API_KEY MainSequence platform secret."
        ),
    )
    account_register_parser.add_argument(
        "--account-family",
        choices=[BINANCE_SPOT_ACCOUNT_FAMILY, BINANCE_USDM_FUTURES_ACCOUNT_FAMILY],
        default=BINANCE_SPOT_ACCOUNT_FAMILY,
        help="Binance account family to read for each key.",
    )
    account_register_parser.add_argument(
        "--is-paper",
        action="store_true",
        help="Mark the registered account as a paper account.",
    )
    account_register_parser.set_defaults(handler=_run_account_register)

    return parser


def _run_register_top_market_cap_assets(args: argparse.Namespace) -> int:
    request = TopMarketCapRegistrationRequest(
        asset_class=args.asset_class,
        top_n=args.top_n,
        quote_asset=args.quote_asset,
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
        force_update=args.force_update,
    )
    try:
        run_ohlc_bars_datanode(request=request)
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc
    return 0


def _run_account_register(args: argparse.Namespace) -> int:
    from ..account.services import register_binance_account, resolve_api_keys

    try:
        api_keys = resolve_api_keys(args.api_keys)
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc

    results = []
    try:
        for api_key in api_keys:
            result = register_binance_account(
                account_family=args.account_family,
                api_key=api_key,
                is_paper=args.is_paper,
            )
            results.append(result)
    except ValueError as exc:
        raise CliError(str(exc), exit_code=2) from exc

    for result in results:
        # Never print the API key/secret; only the fingerprint-derived identity.
        print(
            f"Registered account {result.account_unique_identifier} "
            f"(uid={result.account_uid}, family={result.account_family}, "
            f"detail={result.detail_table}, holdings_rows={result.holdings_rows})"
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
