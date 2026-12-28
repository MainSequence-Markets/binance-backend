"""CLI renderers for registered Binance accounts."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict


def _print(value) -> None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    elif hasattr(value, "__dataclass_fields__"):
        value = asdict(value)
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def configure_register_parser(parser: argparse.ArgumentParser) -> None:
    parser.description = "Enter managed credentials interactively on a private terminal."
    parser.add_argument(
        "--paper",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Use the Binance paper environment (default); --no-paper selects live.",
    )
    parser.add_argument("--account-name")
    parser.add_argument("--plan-only", action="store_true")
    parser.set_defaults(handler=run_account_register_command)


def configure_list_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--search")
    parser.add_argument("--active", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--ordering", default="account_name")
    parser.set_defaults(handler=run_account_list_command)


def configure_get_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("account_uid")
    parser.set_defaults(handler=run_account_get_command)


def configure_update_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("account_uid")
    parser.add_argument("--account-name")
    parser.add_argument(
        "--active",
        action=argparse.BooleanOptionalAction,
        default=None,
    )
    parser.set_defaults(handler=run_account_update_command)


def configure_refresh_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("account_uid")
    parser.set_defaults(handler=run_account_refresh_command)


def configure_remove_keys_parser(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Clear the account's stored keys; the owner, the account and all it owns stay. Dry run "
        "without --execute."
    )
    parser.add_argument("account_uid")
    parser.add_argument("--execute", action="store_true")
    parser.set_defaults(handler=run_account_remove_keys_command)


def configure_delete_parser(parser: argparse.ArgumentParser) -> None:
    parser.description = (
        "Delete the account and everything it owns: portfolios, bars feeds, signals and its "
        "whole Markets history (ADR 0028). Without --execute, only the preflight."
    )
    parser.add_argument("account_uid")
    parser.add_argument("--execute", action="store_true")
    parser.set_defaults(handler=run_account_delete_command)


def run_account_register_command(args: argparse.Namespace) -> int:
    import sys
    from getpass import getpass

    if not sys.stdin.isatty():
        raise ValueError("Use the authenticated site to register an account.")
    from binance_connectors.account.credentials import submitted_binance_credentials
    from binance_connectors.account.services import plan_binance_account, register_binance_account

    common = {
        "credentials": submitted_binance_credentials(
            api_key=getpass("API key: "), secret_key=getpass("API secret: ")
        ),
        "paper": args.paper,
    }
    if args.plan_only:
        _print(plan_binance_account(**common))
        return 0
    result = register_binance_account(
        **common,
        account_name=args.account_name,
    )
    _print(result)
    return 0


def run_account_list_command(args: argparse.Namespace) -> int:
    from binance_connectors.account.services import list_account_registrations

    items, total = list_account_registrations(
        limit=args.limit,
        offset=args.offset,
        search=args.search,
        active=args.active,
        ordering=args.ordering,
    )
    _print({"items": items, "total": total, "limit": args.limit, "offset": args.offset})
    return 0


def run_account_get_command(args: argparse.Namespace) -> int:
    from binance_connectors.account.services import get_account_registration

    item = get_account_registration(args.account_uid)
    if item is None:
        raise SystemExit(f"Binance account registration {args.account_uid} does not exist.")
    _print(item)
    return 0


def run_account_update_command(args: argparse.Namespace) -> int:
    from binance_connectors.account.services import update_account_registration

    if all(
        value is None
        for value in (
            args.account_name,
            args.active,
        )
    ):
        raise SystemExit("At least one account field must be provided.")
    _print(
        update_account_registration(
            args.account_uid,
            account_name=args.account_name,
            account_is_active=args.active,
        )
    )
    return 0


def run_account_refresh_command(args: argparse.Namespace) -> int:
    from binance_connectors.account.services import refresh_binance_account

    _print(refresh_binance_account(args.account_uid))
    return 0


def run_account_remove_keys_command(args: argparse.Namespace) -> int:
    """Clear the account's keys; without ``--execute``, say what would change (ADR 0028)."""
    from binance_connectors.account.services import get_account_registration, remove_account_keys

    account = get_account_registration(args.account_uid)
    if account is None:
        raise SystemExit(f"Binance account registration {args.account_uid} does not exist.")
    if not args.execute:
        _print(
            {
                "allowed": True,
                "account_uid": args.account_uid,
                "credential_source": account.get("credential_source"),
                "detail": (
                    "The stored keys will be removed. The owner, the account, its history, "
                    "portfolios and configurations stay; runs fail until keys are registered "
                    "again. Main Sequence Secrets a registration made before revision 0018 "
                    "still references are deleted when this application created them and kept "
                    "otherwise."
                ),
            }
        )
        return 0
    _print(remove_account_keys(args.account_uid))
    return 0


def run_account_delete_command(args: argparse.Namespace) -> int:
    """Delete the account and all it owns; without ``--execute``, only the preflight."""
    from binance_connectors.account.deletion import delete_account, preflight_account_delete

    if not args.execute:
        _print(preflight_account_delete(args.account_uid).summary())
        return 0
    _print(delete_account(args.account_uid).summary())
    return 0
