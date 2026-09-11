"""CLI handlers for ADR 0013 durable signal and portfolio resources."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from typing import Any


def _print(value: Any) -> None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def _page(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--search")
    parser.add_argument("--ordering", default="name")
    parser.add_argument("--json", action="store_true", help=argparse.SUPPRESS)


def _job(parser: argparse.ArgumentParser, *, required: bool) -> None:
    parser.add_argument("--schedule-type", choices=["interval", "crontab"], required=required)
    parser.add_argument("--schedule-every", type=int)
    parser.add_argument("--schedule-period", choices=["seconds", "minutes", "hours", "days"])
    parser.add_argument("--schedule-expression")
    parser.add_argument("--schedule-timezone")
    parser.add_argument("--schedule-start-time")
    parser.add_argument("--cpu-request", default="0.25" if required else None)
    parser.add_argument("--memory-request", default="0.5" if required else None)
    parser.add_argument("--max-runtime-seconds", type=int, default=3600 if required else None)
    parser.add_argument(
        "--spot", action=argparse.BooleanOptionalAction, default=False if required else None
    )


def _job_settings(args: argparse.Namespace, *, required: bool = False):
    from src.operations.portfolio_jobs import normalize_job_settings

    if args.schedule_type is None:
        if required:
            raise ValueError("--schedule-type is required.")
        return None
    return normalize_job_settings(
        schedule_type=args.schedule_type,
        schedule_every=args.schedule_every,
        schedule_period=args.schedule_period,
        schedule_expression=args.schedule_expression,
        schedule_timezone=args.schedule_timezone,
        schedule_start_time=args.schedule_start_time,
        cpu_request=args.cpu_request or "0.25",
        memory_request=args.memory_request or "0.5",
        max_runtime_seconds=args.max_runtime_seconds or 3600,
        spot=bool(args.spot),
    )


def configure_signal_job_commands(subparsers) -> None:
    parser = subparsers.add_parser("signal-job", help="Manage Universe-backed market-cap signals.")
    commands = parser.add_subparsers(dest="signal_job_command", required=True)
    list_parser = commands.add_parser("list")
    _page(list_parser)
    list_parser.set_defaults(handler=run_signal_list)
    get_parser = commands.add_parser("get")
    get_parser.add_argument("configuration_uid")
    get_parser.set_defaults(handler=run_signal_get)
    create_parser = commands.add_parser("create")
    create_parser.add_argument("--name", required=True)
    create_parser.add_argument("--description")
    create_parser.add_argument("--universe-uid", required=True)
    create_parser.add_argument("--maximum-forward-fill-seconds", type=int, default=172_800)
    _job(create_parser, required=True)
    create_parser.set_defaults(handler=run_signal_create)
    update_parser = commands.add_parser("update")
    update_parser.add_argument("configuration_uid")
    update_parser.add_argument("--name")
    update_parser.add_argument("--description")
    update_parser.add_argument("--universe-uid")
    update_parser.add_argument("--maximum-forward-fill-seconds", type=int)
    _job(update_parser, required=False)
    update_parser.set_defaults(handler=run_signal_update)
    delete_parser = commands.add_parser("delete")
    delete_parser.add_argument("configuration_uid")
    delete_parser.add_argument("--execute", action="store_true")
    delete_parser.set_defaults(handler=run_signal_delete)
    for action, handler in (
        ("run", run_signal_run),
        ("pause", run_signal_pause),
        ("reconcile", run_signal_reconcile),
    ):
        action_parser = commands.add_parser(action)
        action_parser.add_argument("configuration_uid")
        if action == "reconcile":
            _job(action_parser, required=False)
        action_parser.set_defaults(handler=handler)
    resume_parser = commands.add_parser("resume")
    resume_parser.add_argument("configuration_uid")
    _job(resume_parser, required=True)
    resume_parser.set_defaults(handler=run_signal_resume)
    runs_parser = commands.add_parser("runs")
    runs_parser.add_argument("configuration_uid")
    runs_parser.add_argument("--limit", type=int, default=25)
    runs_parser.set_defaults(handler=run_signal_runs)
    observations_parser = commands.add_parser("observations")
    observations_parser.add_argument("configuration_uid")
    observations_parser.add_argument("--limit", type=int, default=100)
    observations_parser.set_defaults(handler=run_signal_observations)


def configure_rebalance_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "portfolio-rebalance", help="Manage reusable persisted-calendar rebalance definitions."
    )
    commands = parser.add_subparsers(dest="portfolio_rebalance_command", required=True)
    list_parser = commands.add_parser("list")
    _page(list_parser)
    list_parser.set_defaults(handler=run_rebalance_list)
    get_parser = commands.add_parser("get")
    get_parser.add_argument("configuration_uid")
    get_parser.set_defaults(handler=run_rebalance_get)
    create_parser = commands.add_parser("create")
    _rebalance_fields(create_parser, create=True)
    create_parser.set_defaults(handler=run_rebalance_create)
    update_parser = commands.add_parser("update")
    update_parser.add_argument("configuration_uid")
    _rebalance_fields(update_parser, create=False)
    update_parser.set_defaults(handler=run_rebalance_update)
    delete_parser = commands.add_parser("delete")
    delete_parser.add_argument("configuration_uid")
    delete_parser.add_argument("--execute", action="store_true")
    delete_parser.set_defaults(handler=run_rebalance_delete)


def _rebalance_fields(parser: argparse.ArgumentParser, *, create: bool) -> None:
    parser.add_argument("--name", required=create)
    parser.add_argument("--description")
    parser.add_argument("--calendar-identifier", default="CRYPTO_24_7" if create else None)
    parser.add_argument("--session-label", default="regular" if create else None)
    parser.add_argument(
        "--rebalance-event",
        choices=["market_open", "market_close"],
        default="market_close" if create else None,
    )
    parser.add_argument("--event-offset-seconds", type=int, default=0 if create else None)
    parser.add_argument(
        "--rebalance-cadence",
        choices=["every_session", "weekly"],
        default="every_session" if create else None,
    )
    parser.add_argument("--rebalance-weekday", type=int, default=0 if create else None)


def configure_portfolio_resource_commands(commands) -> None:
    list_parser = commands.add_parser("list")
    _page(list_parser)
    list_parser.set_defaults(handler=run_portfolio_list)
    get_parser = commands.add_parser("get")
    get_parser.add_argument("configuration_uid")
    get_parser.set_defaults(handler=run_portfolio_get)
    create_parser = commands.add_parser("create")
    _portfolio_fields(create_parser, create=True)
    _job(create_parser, required=True)
    create_parser.set_defaults(handler=run_portfolio_create)
    update_parser = commands.add_parser("update")
    update_parser.add_argument("configuration_uid")
    _portfolio_fields(update_parser, create=False)
    _job(update_parser, required=False)
    update_parser.set_defaults(handler=run_portfolio_update)
    delete_parser = commands.add_parser("delete")
    delete_parser.add_argument("configuration_uid")
    delete_parser.add_argument("--execute", action="store_true")
    delete_parser.set_defaults(handler=run_portfolio_delete)
    preflight_parser = commands.add_parser("preflight")
    preflight_parser.add_argument("configuration_uid")
    preflight_parser.set_defaults(handler=run_portfolio_preflight)
    run_parser = commands.add_parser("run")
    run_parser.add_argument("configuration_uid")
    run_parser.set_defaults(handler=run_portfolio_run)
    runs_parser = commands.add_parser("runs")
    runs_parser.add_argument("configuration_uid")
    runs_parser.add_argument("--limit", type=int, default=25)
    runs_parser.set_defaults(handler=run_portfolio_runs)


def _portfolio_fields(parser: argparse.ArgumentParser, *, create: bool) -> None:
    parser.add_argument("--name", required=create)
    parser.add_argument("--description")
    parser.add_argument("--signal-configuration-uid", required=create)
    parser.add_argument("--bars-configuration-uid", required=create)
    parser.add_argument("--rebalance-configuration-uid", required=create)
    parser.add_argument("--valuation-quote-asset-uid", required=create)
    parser.add_argument("--upsample-frequency-id", default="1d" if create else None)
    parser.add_argument("--interpolation-rule", default="ffill" if create else None)
    parser.add_argument("--valuation-column", default="close" if create else None)
    parser.add_argument(
        "--valuation-maximum-staleness-seconds", type=int, default=86_400 if create else None
    )
    parser.add_argument(
        "--fail-on-missing-prices",
        action=argparse.BooleanOptionalAction,
        default=True if create else None,
    )
    parser.add_argument("--commission-fee", type=float, default=0.00018 if create else None)


def _row(row: Any) -> dict[str, Any]:
    return row.model_dump(mode="json")


def run_signal_list(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import list_signal_configurations

    rows, total = list_signal_configurations(
        limit=args.limit, offset=args.offset, search=args.search, ordering=args.ordering
    )
    _print({"items": [_row(row) for row in rows], "total": total})
    return 0


def run_signal_get(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import get_signal_configuration
    from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

    row = get_signal_configuration(args.configuration_uid)
    if row is None:
        raise ValueError(f"Signal configuration {args.configuration_uid} does not exist.")
    _print({**_row(row), "signal_uid": build_universe_market_cap_signal(row).signal_uid})
    return 0


def run_signal_create(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import create_signal_job

    row = create_signal_job(
        job_settings=_job_settings(args, required=True),
        name=args.name,
        description=args.description,
        universe_uid=args.universe_uid,
        maximum_forward_fill_seconds=args.maximum_forward_fill_seconds,
    )
    _print({"executed": True, "configuration": _row(row)})
    return 0


def run_signal_update(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import provision_configuration_job
    from src.portfolios.configurations import update_signal_configuration

    values = {
        "name": args.name,
        "description": args.description,
        "universe_uid": args.universe_uid,
        "maximum_forward_fill_seconds": args.maximum_forward_fill_seconds,
    }
    values = {key: value for key, value in values.items() if value is not None}
    settings = _job_settings(args)
    if not values and settings is None:
        raise ValueError("At least one signal or Job setting is required.")
    row = update_signal_configuration(args.configuration_uid, **values)
    if settings is not None:
        provision_configuration_job(row, kind="signal", settings=settings)
    _print({"executed": True, "configuration": _row(row)})
    return 0


def run_signal_delete(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import delete_signal_job

    if not args.execute:
        _print({"allowed": True, "configuration_uid": args.configuration_uid, "executed": False})
    else:
        _print(delete_signal_job(args.configuration_uid))
    return 0


def run_signal_run(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import launch_signal_job

    _print({"executed": True, **asdict(launch_signal_job(args.configuration_uid))})
    return 0


def run_signal_pause(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import pause_signal_job

    _print({"executed": True, "job": pause_signal_job(args.configuration_uid)})
    return 0


def run_signal_resume(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import resume_signal_job

    _print(
        {
            "executed": True,
            "job": resume_signal_job(
                args.configuration_uid, settings=_job_settings(args, required=True)
            ),
        }
    )
    return 0


def run_signal_reconcile(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import reconcile_signal_job

    _print(
        {
            "executed": True,
            "configuration": _row(
                reconcile_signal_job(args.configuration_uid, settings=_job_settings(args))
            ),
        }
    )
    return 0


def run_signal_runs(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import list_configuration_runs
    from src.portfolios.configurations import get_signal_configuration

    row = get_signal_configuration(args.configuration_uid)
    if row is None:
        raise ValueError(f"Signal configuration {args.configuration_uid} does not exist.")
    _print([asdict(value) for value in list_configuration_runs(row, limit=args.limit)])
    return 0


def run_signal_observations(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import get_signal_configuration
    from src.portfolios.signal_history import read_signal_observation_matrix
    from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

    row = get_signal_configuration(args.configuration_uid)
    if row is None:
        raise ValueError(f"Signal configuration {args.configuration_uid} does not exist.")
    signal_uid = build_universe_market_cap_signal(row).signal_uid
    _print(
        read_signal_observation_matrix(
            signal_uid=signal_uid, observation_limit=args.limit
        ).summary()
    )
    return 0


def run_rebalance_list(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import list_rebalance_configurations

    rows, total = list_rebalance_configurations(
        limit=args.limit, offset=args.offset, search=args.search, ordering=args.ordering
    )
    _print({"items": [_row(row) for row in rows], "total": total})
    return 0


def run_rebalance_get(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import get_rebalance_configuration

    row = get_rebalance_configuration(args.configuration_uid)
    if row is None:
        raise ValueError(f"Rebalance configuration {args.configuration_uid} does not exist.")
    _print(row)
    return 0


def _rebalance_values(args: argparse.Namespace) -> dict[str, Any]:
    return {
        key: value
        for key, value in {
            "name": args.name,
            "description": args.description,
            "calendar_identifier": args.calendar_identifier,
            "session_label": args.session_label,
            "rebalance_event": args.rebalance_event,
            "event_offset_seconds": args.event_offset_seconds,
            "rebalance_cadence": args.rebalance_cadence,
            "rebalance_weekday": args.rebalance_weekday,
        }.items()
        if value is not None
    }


def run_rebalance_create(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import create_rebalance_configuration

    _print(
        {
            "executed": True,
            "configuration": _row(create_rebalance_configuration(**_rebalance_values(args))),
        }
    )
    return 0


def run_rebalance_update(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import update_rebalance_configuration

    values = _rebalance_values(args)
    if not values:
        raise ValueError("At least one rebalance setting is required.")
    _print(
        {
            "executed": True,
            "configuration": _row(update_rebalance_configuration(args.configuration_uid, **values)),
        }
    )
    return 0


def run_rebalance_delete(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import delete_rebalance_configuration

    if not args.execute:
        _print({"allowed": True, "configuration_uid": args.configuration_uid, "executed": False})
    else:
        _print(delete_rebalance_configuration(args.configuration_uid))
    return 0


def run_portfolio_list(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import list_portfolio_configurations

    rows, total = list_portfolio_configurations(
        limit=args.limit, offset=args.offset, search=args.search, ordering=args.ordering
    )
    _print({"items": [_row(row) for row in rows], "total": total})
    return 0


def run_portfolio_get(args: argparse.Namespace) -> int:
    from src.portfolios.configurations import get_portfolio_configuration

    row = get_portfolio_configuration(args.configuration_uid)
    if row is None:
        raise ValueError(f"Portfolio configuration {args.configuration_uid} does not exist.")
    _print(row)
    return 0


def _portfolio_values(args: argparse.Namespace) -> dict[str, Any]:
    return {
        key: value
        for key, value in {
            "name": args.name,
            "description": args.description,
            "signal_configuration_uid": args.signal_configuration_uid,
            "bars_configuration_uid": args.bars_configuration_uid,
            "rebalance_configuration_uid": args.rebalance_configuration_uid,
            "valuation_quote_asset_uid": args.valuation_quote_asset_uid,
            "upsample_frequency_id": args.upsample_frequency_id,
            "intraday_bar_interpolation_rule": args.interpolation_rule,
            "valuation_column": args.valuation_column,
            "valuation_maximum_staleness_seconds": args.valuation_maximum_staleness_seconds,
            "fail_on_missing_prices": args.fail_on_missing_prices,
            "commission_fee": args.commission_fee,
        }.items()
        if value is not None
    }


def run_portfolio_create(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import create_portfolio_job

    row = create_portfolio_job(
        job_settings=_job_settings(args, required=True), **_portfolio_values(args)
    )
    _print({"executed": True, "configuration": _row(row)})
    return 0


def run_portfolio_update(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import provision_configuration_job
    from src.portfolios.configurations import update_portfolio_configuration

    values = _portfolio_values(args)
    settings = _job_settings(args)
    if not values and settings is None:
        raise ValueError("At least one portfolio or Job setting is required.")
    row = update_portfolio_configuration(args.configuration_uid, **values)
    if settings is not None:
        provision_configuration_job(row, kind="portfolio", settings=settings)
    _print({"executed": True, "configuration": _row(row)})
    return 0


def run_portfolio_delete(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import delete_portfolio_job

    if not args.execute:
        _print({"allowed": True, "configuration_uid": args.configuration_uid, "executed": False})
    else:
        _print(delete_portfolio_job(args.configuration_uid))
    return 0


def run_portfolio_preflight(args: argparse.Namespace) -> int:
    from src.portfolios.execution import preflight_portfolio_configuration

    _print(preflight_portfolio_configuration(args.configuration_uid).summary())
    return 0


def run_portfolio_run(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import launch_portfolio_job

    _print({"executed": True, **asdict(launch_portfolio_job(args.configuration_uid))})
    return 0


def run_portfolio_runs(args: argparse.Namespace) -> int:
    from src.operations.portfolio_jobs import list_configuration_runs
    from src.portfolios.configurations import get_portfolio_configuration

    row = get_portfolio_configuration(args.configuration_uid)
    if row is None:
        raise ValueError(f"Portfolio configuration {args.configuration_uid} does not exist.")
    _print([asdict(value) for value in list_configuration_runs(row, limit=args.limit)])
    return 0


__all__ = [
    "configure_portfolio_resource_commands",
    "configure_rebalance_commands",
    "configure_signal_job_commands",
]
