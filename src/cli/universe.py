"""CLI handlers for registered Asset Universe lifecycle operations."""

from __future__ import annotations

import argparse
import json


def _print(value) -> None:
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def configure_list_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--search")
    parser.add_argument("--active", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--ordering", default="display_name")
    parser.set_defaults(handler=run_list_command)


def configure_get_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("universe_uid")
    parser.set_defaults(handler=run_get_command)


def configure_create_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source-uid", required=True)
    parser.add_argument("--display-name")
    parser.set_defaults(handler=run_create_command)


def configure_update_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("universe_uid")
    parser.add_argument("--display-name")
    parser.add_argument("--description")
    parser.add_argument("--active", action=argparse.BooleanOptionalAction, default=None)
    parser.set_defaults(handler=run_update_command)


def configure_action_parser(parser: argparse.ArgumentParser, *, handler) -> None:
    parser.add_argument("universe_uid")
    parser.set_defaults(handler=handler)


def configure_delete_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("universe_uid")
    parser.add_argument("--execute", action="store_true")
    parser.set_defaults(handler=run_delete_command)


def configure_run_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("universe_uid")
    parser.add_argument("--execute", action="store_true")
    parser.set_defaults(handler=run_run_command)


def run_list_command(args: argparse.Namespace) -> int:
    from src.universes import list_asset_universes

    rows, total = list_asset_universes(
        limit=args.limit,
        offset=args.offset,
        search=args.search,
        active=args.active,
        ordering=args.ordering,
    )
    _print({"items": rows, "total": total})
    return 0


def run_get_command(args: argparse.Namespace) -> int:
    from src.universes import get_asset_universe_view

    row = get_asset_universe_view(args.universe_uid)
    if row is None:
        raise ValueError(f"Asset Universe {args.universe_uid} does not exist.")
    _print(row)
    return 0


def run_create_command(args: argparse.Namespace) -> int:
    from src.universes import create_asset_universe_configuration

    _print(
        create_asset_universe_configuration(
            source_uid=args.source_uid, display_name=args.display_name
        )
    )
    return 0


def run_update_command(args: argparse.Namespace) -> int:
    from src.universes import update_asset_universe

    values = {
        key: value
        for key, value in {
            "display_name": args.display_name,
            "description": args.description,
            "is_active": args.active,
        }.items()
        if value is not None
    }
    if not values:
        raise ValueError("At least one Asset Universe field must be provided.")
    _print(update_asset_universe(args.universe_uid, **values))
    return 0


def _set_active(universe_uid: str, *, active: bool) -> int:
    from src.universes import get_asset_universe_view, set_asset_universe_active

    set_asset_universe_active(universe_uid, is_active=active)
    _print(get_asset_universe_view(universe_uid))
    return 0


def run_activate_command(args: argparse.Namespace) -> int:
    return _set_active(args.universe_uid, active=True)


def run_deactivate_command(args: argparse.Namespace) -> int:
    return _set_active(args.universe_uid, active=False)


def run_delete_command(args: argparse.Namespace) -> int:
    from src.universes import delete_asset_universe, get_asset_universe_view

    row = get_asset_universe_view(args.universe_uid)
    if row is None:
        raise ValueError(f"Asset Universe {args.universe_uid} does not exist.")
    if not args.execute:
        _print(
            {
                "allowed": True,
                "universe_uid": args.universe_uid,
                "asset_category_uid": row["asset_category_uid"],
                "executed": False,
            }
        )
        return 0
    _print(delete_asset_universe(args.universe_uid))
    return 0


def run_run_command(args: argparse.Namespace) -> int:
    from src.universes import run_asset_universe

    _print(run_asset_universe(args.universe_uid, execute=args.execute))
    return 0


def configure_market_cap_datanode_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--universe-uid", required=True)
    parser.set_defaults(handler=run_market_cap_datanode_command)


def run_market_cap_datanode_command(args: argparse.Namespace) -> int:
    from src.data_nodes.base_currency_market_cap import run_base_currency_market_cap_datanode

    error, frame = run_base_currency_market_cap_datanode(args.universe_uid)
    if error:
        raise RuntimeError("Base-currency market-cap DataNode update failed.")
    _print({"universe_uid": args.universe_uid, "published_row_count": len(frame.index)})
    return 0
