"""Main Sequence Job orchestration for stored Binance bars configurations.

`.mainsequence/workflows/binance-connectors-api.yaml` declares the `Binance Bars Update` Job, whose
runs each execute one configuration (``--configuration-uid <uid>``), and its dispatcher, which holds
the daily schedule (ADR 0021). The dispatcher's scheduled run carries ``--scheduled`` and starts one
run of the bars Job per enabled, scheduled configuration, through the ``runner`` policy it
declares on that Job: a Job cannot declare access to itself. No code here creates a Job or changes its schedule.
"""

from __future__ import annotations

import argparse
import uuid
from collections.abc import Iterator, Sequence
from typing import Any

from ms_markets_connectors.operations import bar_updates as _shared_bar_updates
from ms_markets_connectors.operations.bar_updates import BarsUpdateJobRun as BinanceBarsUpdateJobRun
from ms_markets_connectors.operations.bar_updates import (
    BarsUpdateSubmission as BinanceBarsUpdateSubmission,
)

from binance_connectors.operations.configuration_jobs import (
    RUN_SCAN_LIMIT,
    RUNNING_JOB_STATUSES,
    SCHEDULED_ARGUMENT,
    configuration_uid_from_command_args,
)
from binance_connectors.provider_identity import VENUE
from binance_connectors.settings import JOB_NAME_PREFIX

BINANCE_BARS_UPDATE_JOB_NAME = f"{JOB_NAME_PREFIX} Bars Update"
BINANCE_BARS_UPDATE_EXECUTION_PATH = "src/jobs/run_binance_bars_update.py"
BINANCE_BARS_UPDATE_DISPATCHER_JOB_NAME = f"{JOB_NAME_PREFIX} Bars Update Dispatcher"
BINANCE_BARS_UPDATE_DISPATCHER_EXECUTION_PATH = "src/jobs/dispatch_binance_bars_update.py"
BINANCE_BARS_WORKFLOW_PATH = ".mainsequence/workflows/binance-connectors-api.yaml"


def _resolve_update_job() -> Any:
    return _shared_bar_updates._resolve_update_job(
        bars_update_execution_path=BINANCE_BARS_UPDATE_EXECUTION_PATH,
        bars_update_job_name=BINANCE_BARS_UPDATE_JOB_NAME,
        bars_workflow_path=BINANCE_BARS_WORKFLOW_PATH,
    )


def launch_binance_bars_update(
    configuration_uid: uuid.UUID | str,
) -> BinanceBarsUpdateSubmission:
    from binance_connectors.market_data import resolve_market_data_update

    return _shared_bar_updates.launch_bars_update(
        configuration_uid,
        resolve_market_data_update=resolve_market_data_update,
        resolve_update_job=_resolve_update_job,
    )


def get_binance_bars_update_job_run(
    job_run_uid: uuid.UUID | str,
) -> BinanceBarsUpdateJobRun | None:
    return _shared_bar_updates.get_bars_update_job_run(
        job_run_uid, bars_update_job_name=BINANCE_BARS_UPDATE_JOB_NAME, venue=VENUE
    )


def _recent_update_runs(job_uid: Any) -> Iterator[Any]:
    return _shared_bar_updates._recent_update_runs(job_uid, run_scan_limit=RUN_SCAN_LIMIT)


def _active_configuration_uids(job: Any) -> set[str]:
    return _shared_bar_updates._active_configuration_uids(
        job,
        running_job_statuses=RUNNING_JOB_STATUSES,
        configuration_uid_from_command_args=configuration_uid_from_command_args,
        recent_update_runs=_recent_update_runs,
    )


def dispatch_scheduled_bar_updates() -> dict[str, Any]:
    from binance_connectors.market_data import scheduled_bar_configuration_uids

    return _shared_bar_updates.dispatch_scheduled_bar_updates(
        scheduled_bar_configuration_uids=scheduled_bar_configuration_uids,
        active_configuration_uids=_active_configuration_uids,
        resolve_update_job=_resolve_update_job,
    )


def build_bars_dispatcher_argument_parser() -> argparse.ArgumentParser:
    """Arguments of the bars dispatcher: its scheduled run's ``--scheduled`` and nothing else."""
    parser = argparse.ArgumentParser(
        prog=BINANCE_BARS_UPDATE_DISPATCHER_EXECUTION_PATH,
        description=(
            f"Start one {BINANCE_BARS_UPDATE_JOB_NAME!r} run per enabled, scheduled stored bar "
            "configuration."
        ),
    )
    parser.add_argument(
        SCHEDULED_ARGUMENT,
        action="store_true",
        required=True,
        help=(
            "Start one run per enabled, scheduled bar configuration (the dispatcher's scheduled "
            "run)."
        ),
    )
    return parser


def run_bars_dispatcher_job(argv: Sequence[str] | None = None) -> dict[str, Any]:
    """Entry point of the bars dispatcher Job: the scheduled dispatch."""
    build_bars_dispatcher_argument_parser().parse_args(argv)
    return dispatch_scheduled_bar_updates()


__all__ = [
    "BINANCE_BARS_UPDATE_DISPATCHER_EXECUTION_PATH",
    "BINANCE_BARS_UPDATE_DISPATCHER_JOB_NAME",
    "BINANCE_BARS_UPDATE_EXECUTION_PATH",
    "BINANCE_BARS_UPDATE_JOB_NAME",
    "BINANCE_BARS_WORKFLOW_PATH",
    "BinanceBarsUpdateJobRun",
    "BinanceBarsUpdateSubmission",
    "build_bars_dispatcher_argument_parser",
    "dispatch_scheduled_bar_updates",
    "get_binance_bars_update_job_run",
    "launch_binance_bars_update",
    "run_bars_dispatcher_job",
]
