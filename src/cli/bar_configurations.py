"""CLI for domain-level Binance Bars Configuration resources."""

from __future__ import annotations

import argparse
import json
from typing import Any


def _print(value: Any) -> None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def configure_bar_configuration_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "bars-configuration",
        help="Manage reusable Binance bars profiles without using MetaTable UIDs.",
    )
    commands = parser.add_subparsers(dest="bars_configuration_command", required=True)
    list_parser = commands.add_parser("list")
    list_parser.add_argument("--limit", type=int, default=25)
    list_parser.add_argument("--offset", type=int, default=0)
    list_parser.add_argument("--search")
    list_parser.add_argument("--ordering", default="name")
    list_parser.set_defaults(handler=run_list)

    get_parser = commands.add_parser("get")
    get_parser.add_argument("configuration_uid")
    get_parser.set_defaults(handler=run_get)

    create_parser = commands.add_parser("create")
    create_parser.add_argument("--name", required=True)
    create_parser.add_argument("--description")
    create_parser.add_argument("--bar-kind", choices=["trade_time"], default="trade_time")
    create_parser.add_argument("--frequency-id", choices=["1d"], default="1d")
    create_parser.set_defaults(handler=run_create)

    update_parser = commands.add_parser("update")
    update_parser.add_argument("configuration_uid")
    update_parser.add_argument("--name")
    update_parser.add_argument("--description")
    update_parser.add_argument(
        "--enabled",
        action=argparse.BooleanOptionalAction,
        default=None,
    )
    update_parser.set_defaults(handler=run_update)

    delete_parser = commands.add_parser("delete")
    delete_parser.add_argument("configuration_uid")
    delete_parser.add_argument("--execute", action="store_true")
    delete_parser.set_defaults(handler=run_delete)

    resolve_parser = commands.add_parser("resolve")
    resolve_parser.add_argument("configuration_uid")
    resolve_parser.set_defaults(handler=run_resolve)


def run_list(args: argparse.Namespace) -> int:
    from src.market_data import list_bar_configurations

    rows, total = list_bar_configurations(
        limit=args.limit,
        offset=args.offset,
        search=args.search,
        ordering=args.ordering,
    )
    _print({"items": [row.model_dump(mode="json") for row in rows], "total": total})
    return 0


def run_get(args: argparse.Namespace) -> int:
    from src.market_data import get_bar_configuration

    row = get_bar_configuration(args.configuration_uid)
    if row is None:
        raise ValueError(f"Bars configuration {args.configuration_uid} does not exist.")
    _print(row)
    return 0


def run_create(args: argparse.Namespace) -> int:
    from src.market_data import create_bar_configuration

    _print(
        create_bar_configuration(
            name=args.name,
            description=args.description,
            bar_kind=args.bar_kind,
            frequency_id=args.frequency_id,
        )
    )
    return 0


def run_update(args: argparse.Namespace) -> int:
    from src.market_data import update_bar_configuration

    values = {
        key: value
        for key, value in {
            "name": args.name,
            "description": args.description,
            "enabled": args.enabled,
        }.items()
        if value is not None
    }
    if not values:
        raise ValueError("At least one Bars Configuration field is required.")
    _print(update_bar_configuration(args.configuration_uid, **values))
    return 0


def run_delete(args: argparse.Namespace) -> int:
    from src.market_data import delete_bar_configuration

    if not args.execute:
        _print(
            {
                "allowed": True,
                "configuration_uid": args.configuration_uid,
                "executed": False,
            }
        )
    else:
        _print(delete_bar_configuration(args.configuration_uid))
    return 0


def run_resolve(args: argparse.Namespace) -> int:
    from src.market_data import resolve_bar_configuration

    resolved = resolve_bar_configuration(args.configuration_uid)
    _print(
        {
            "configuration": resolved.configuration.model_dump(mode="json"),
            "dataset_identifier": resolved.time_index_meta_table.identifier,
            "cadence": resolved.time_index_meta_table.cadence,
            "columns": [column.name for column in resolved.storage.__table__.columns],
        }
    )
    return 0


__all__ = ["configure_bar_configuration_commands"]
