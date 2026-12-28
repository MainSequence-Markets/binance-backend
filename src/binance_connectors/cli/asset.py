from __future__ import annotations

import argparse
import json

from binance_connectors.assets import (
    build_binance_instrument_registration_plan,
    register_binance_instrument_assets,
    resolve_binance_instrument_registration_plan,
)


def configure_register_parser(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Register Binance instrument assets with Binance's immutable asset UUID as identity. "
        "OpenFIGI metadata is optional enrichment."
    )
    parser.add_argument(
        "--symbols",
        required=True,
        help="Comma-separated list of exact Binance symbols to register.",
    )
    parser.add_argument(
        "--account-uid",
        required=True,
        help=("Registered Binance Account UID whose stored keys are used for provider access."),
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Execute the MainSequence registration after printing the plan.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="HTTP timeout in seconds for provider and Main Sequence requests.",
    )
    parser.set_defaults(handler=run_register_command)


def configure_link_calendars_parser(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Once per Environment (ADR 0026): link the Binance assets this project registered that "
        "have no trading calendar to the calendar of their class (CRYPTO_24_7, or CRYPTO_24_7 for "
        "crypto). ms-markets 4 refuses a price update for an asset without one. An asset that has "
        "a calendar is never written. Without --execute it only reports how many assets each "
        "calendar has and how many have no calendar."
    )
    parser.add_argument("--execute", action="store_true", help="Write the missing links.")
    parser.set_defaults(handler=run_link_calendars_command)


def run_link_calendars_command(args: argparse.Namespace) -> int:
    from binance_connectors.operations.asset_calendars import link_binance_asset_calendars

    report = link_binance_asset_calendars(execute=args.execute)
    print(json.dumps(report, indent=2, sort_keys=True, default=str))
    return 0 if report.get("succeeded") else 1


def _parse_symbols(raw_symbols: str | None) -> list[str] | None:
    if not raw_symbols:
        return None
    symbols = [symbol.strip().upper() for symbol in raw_symbols.split(",") if symbol.strip()]
    return symbols or None


def run_register_command(args: argparse.Namespace) -> int:
    symbols = _parse_symbols(args.symbols)
    if not symbols:
        raise SystemExit("--symbols must contain at least one exact Binance symbol.")

    # Resolving existing assets + executing registration go through ms-markets MetaTables.
    from binance_connectors.runtime import start_markets_engine

    start_markets_engine()

    plan = build_binance_instrument_registration_plan(
        account_uid=args.account_uid,
        symbols=symbols,
        timeout=args.timeout,
    )
    resolution = resolve_binance_instrument_registration_plan(
        plan,
        timeout=args.timeout,
    )

    print("Planned Binance instrument registration")
    summary = {**plan.summary(), **resolution.summary()}
    print(json.dumps(summary, indent=2, sort_keys=True))

    if plan.openfigi_unmatched_symbols:
        print("Optional OpenFIGI enrichment was unavailable for these registered candidates:")
        for symbol in plan.openfigi_unmatched_symbols:
            warning = plan.warnings_by_symbol.get(symbol)
            if warning:
                print(f"  - {symbol}: {warning}")
            else:
                print(f"  - {symbol}")

    if not args.execute:
        print("Dry run only. Pass --execute to register the missing assets.")
        return 0

    print("Executing registration against MainSequence...")
    results = register_binance_instrument_assets(
        registration_resolution=resolution,
        timeout=args.timeout,
    )
    print(
        json.dumps(
            {
                # Values are ms-markets asset uid strings (JSON-safe).
                "resolved_assets": results["assets"],
                "existing_assets": results["existing_assets"],
                "created_assets": results["created_assets"],
                "openfigi_unmatched_symbols": results["openfigi_unmatched_symbols"],
                "not_registered_missing_binance_symbols": results[
                    "not_registered_missing_binance_symbols"
                ],
                "warnings_by_symbol": results["warnings_by_symbol"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0
