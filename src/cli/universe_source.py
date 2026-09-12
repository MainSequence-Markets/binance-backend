"""CLI handlers for durable market-cap Universe sources."""

from __future__ import annotations

import argparse
import json


def _print(value) -> None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def configure_list_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--search")
    parser.add_argument("--enabled", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--ordering", default="name")
    parser.set_defaults(handler=run_list_command)


def configure_get_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source_uid")
    parser.set_defaults(handler=run_get_command)


def configure_create_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--name", required=True)
    parser.add_argument("--top-n", required=True, type=int)
    parser.add_argument("--source-kind", default="market_cap", choices=["market_cap"])
    parser.add_argument("--provider", default="coinlore", choices=["coinlore"])
    parser.add_argument("--denomination", default="USD", choices=["USD"])
    parser.add_argument(
        "--include-stablecoins", dest="exclude_stablecoins", action="store_false", default=True
    )
    parser.add_argument(
        "--exclude-currency-symbol",
        dest="excluded_currency_symbols",
        action="append",
        default=[],
        metavar="SYMBOL",
        help="Currency symbol to remove before Top-N selection; repeat for multiple symbols.",
    )
    parser.add_argument("--enabled", action=argparse.BooleanOptionalAction, default=True)
    parser.set_defaults(handler=run_create_command)


def configure_update_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source_uid")
    parser.add_argument("--name")
    parser.add_argument("--top-n", type=int)
    parser.add_argument("--source-kind", choices=["market_cap"])
    parser.add_argument("--provider", choices=["coinlore"])
    parser.add_argument("--denomination", choices=["USD"])
    parser.add_argument("--exclude-stablecoins", action=argparse.BooleanOptionalAction, default=None)
    exclusions = parser.add_mutually_exclusive_group()
    exclusions.add_argument(
        "--exclude-currency-symbol",
        dest="excluded_currency_symbols",
        action="append",
        default=None,
        metavar="SYMBOL",
        help="Replacement currency exclusion set; repeat for multiple symbols.",
    )
    exclusions.add_argument(
        "--clear-excluded-currency-symbols",
        dest="excluded_currency_symbols",
        action="store_const",
        const=[],
        help="Remove all explicit currency exclusions.",
    )
    parser.add_argument("--enabled", action=argparse.BooleanOptionalAction, default=None)
    parser.set_defaults(handler=run_update_command)


def configure_delete_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source_uid")
    parser.add_argument("--execute", action="store_true")
    parser.set_defaults(handler=run_delete_command)


def configure_preview_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source_uid")
    parser.set_defaults(handler=run_preview_command)


def run_list_command(args: argparse.Namespace) -> int:
    from src.universes import list_universe_sources

    rows, total = list_universe_sources(
        limit=args.limit,
        offset=args.offset,
        search=args.search,
        enabled=args.enabled,
        ordering=args.ordering,
    )
    _print({"items": [row.model_dump(mode="json") for row in rows], "total": total})
    return 0


def run_get_command(args: argparse.Namespace) -> int:
    from src.universes import get_universe_source

    row = get_universe_source(args.source_uid)
    if row is None:
        raise ValueError(f"Universe source {args.source_uid} does not exist.")
    _print(row)
    return 0


def run_create_command(args: argparse.Namespace) -> int:
    from src.universes import create_universe_source

    _print(
        create_universe_source(
            name=args.name,
            top_n=args.top_n,
            source_kind=args.source_kind,
            provider=args.provider,
            denomination=args.denomination,
            exclude_stablecoins=args.exclude_stablecoins,
            excluded_currency_symbols=args.excluded_currency_symbols,
            enabled=args.enabled,
        )
    )
    return 0


def run_update_command(args: argparse.Namespace) -> int:
    from src.universes import update_universe_source

    values = {
        key: getattr(args, key)
        for key in (
            "name",
            "top_n",
            "source_kind",
            "provider",
            "denomination",
            "exclude_stablecoins",
            "excluded_currency_symbols",
            "enabled",
        )
        if getattr(args, key) is not None
    }
    _print(update_universe_source(args.source_uid, **values))
    return 0


def run_delete_command(args: argparse.Namespace) -> int:
    from src.universes import delete_universe_source, get_universe_source

    if get_universe_source(args.source_uid) is None:
        raise ValueError(f"Universe source {args.source_uid} does not exist.")
    if not args.execute:
        _print({"allowed": True, "source_uid": args.source_uid, "executed": False})
        return 0
    _print(delete_universe_source(args.source_uid))
    return 0


def run_preview_command(args: argparse.Namespace) -> int:
    from src.universes import preview_universe_source

    _print(preview_universe_source(args.source_uid).summary())
    return 0
