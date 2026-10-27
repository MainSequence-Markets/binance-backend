"""Workflow-declared signal and portfolio Jobs for ADR 0013 configurations (ADR 0018).

`.mainsequence/workflows/binance-connectors-api.yaml` declares one Job per kind and one dispatcher
Job per kind. A run of the kind's Job carries ``--configuration-uid <uid>`` and executes that
configuration; the API, the CLI and the dispatcher start such runs. The dispatcher holds the daily
schedule: its scheduled run carries ``--scheduled`` and starts one ``--configuration-uid`` run for
every scheduled configuration, so each configuration run is its own JobRun. The scheduled run
cannot live on the kind's Job, because starting runs of a Job needs ``runner`` on it and a Job
cannot declare access to itself; the dispatcher declares ``runner`` on the kind's Job. The backend
cannot filter JobRuns by their arguments, so runs map back to their configuration through
``JobRun.command_args`` over a bounded scan of the Job's newest runs.
"""

from __future__ import annotations

import argparse
import os
import uuid
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from src.portfolios.configurations import (
    ensure_signal_metadata,
    get_portfolio_configuration,
    get_signal_configuration,
    scheduled_portfolio_configurations,
    scheduled_signal_configurations,
    update_signal_configuration,
)

ConfigurationKind = Literal["signal", "portfolio"]

WORKFLOW_PATH = ".mainsequence/workflows/binance-connectors-api.yaml"
SIGNAL_JOB_NAME = "Binance Market Cap Signal"
PORTFOLIO_JOB_NAME = "Binance Market Cap Portfolio"
SIGNAL_EXECUTION_PATH = "src/jobs/run_binance_market_cap_signal.py"
PORTFOLIO_EXECUTION_PATH = "src/jobs/run_binance_market_cap_portfolio.py"
SIGNAL_DISPATCHER_JOB_NAME = "Binance Market Cap Signal Dispatcher"
PORTFOLIO_DISPATCHER_JOB_NAME = "Binance Market Cap Portfolio Dispatcher"
SIGNAL_DISPATCHER_EXECUTION_PATH = "src/jobs/dispatch_binance_market_cap_signal.py"
PORTFOLIO_DISPATCHER_EXECUTION_PATH = "src/jobs/dispatch_binance_market_cap_portfolio.py"
CONFIGURATION_UID_ARGUMENT = "--configuration-uid"
SCHEDULED_ARGUMENT = "--scheduled"
RUNNING_JOB_STATUSES = frozenset({"PENDING", "QUEUED", "RUNNING", "STARTED"})
# Newest runs read when mapping runs to configurations; the backend lists newest first.
RUN_SCAN_LIMIT = 500


@dataclass(frozen=True, slots=True)
class ConfigurationJobSpec:
    """The kind's Job, which runs one configuration, and the dispatcher that schedules it."""

    kind: ConfigurationKind
    workflow_key: str
    name: str
    execution_path: str
    dispatcher_workflow_key: str
    dispatcher_name: str
    dispatcher_execution_path: str


JOB_SPECS: dict[str, ConfigurationJobSpec] = {
    "signal": ConfigurationJobSpec(
        "signal",
        "binance-market-cap-signal",
        SIGNAL_JOB_NAME,
        SIGNAL_EXECUTION_PATH,
        "binance-market-cap-signal-dispatcher",
        SIGNAL_DISPATCHER_JOB_NAME,
        SIGNAL_DISPATCHER_EXECUTION_PATH,
    ),
    "portfolio": ConfigurationJobSpec(
        "portfolio",
        "binance-market-cap-portfolio",
        PORTFOLIO_JOB_NAME,
        PORTFOLIO_EXECUTION_PATH,
        "binance-market-cap-portfolio-dispatcher",
        PORTFOLIO_DISPATCHER_JOB_NAME,
        PORTFOLIO_DISPATCHER_EXECUTION_PATH,
    ),
}


@dataclass(frozen=True, slots=True)
class JobSubmission:
    configuration_uid: str
    job_uid: str
    job_run_uid: str
    status: str


@dataclass(frozen=True, slots=True)
class ConfigurationJobRun:
    uid: str
    job_uid: str
    job_name: str
    configuration_uid: str | None
    status: str
    execution_start: Any | None
    execution_end: Any | None
    commit_hash: str | None
    runtime_image_uid: str | None
    runtime_image_digest: str | None
    command_args: list[str]
    logs_url: str | None
    failure_message: str | None


@dataclass(frozen=True, slots=True)
class ConfigurationJobState:
    """The kind's declared Job and dispatcher (None before a push creates them) and the latest
    run per configuration."""

    job: Any | None
    latest_runs: dict[str, ConfigurationJobRun]
    dispatcher: Any | None = None


def _canonical_uid(value: Any, *, label: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError as exc:
        raise ValueError(f"{label} must be a valid UUID.") from exc


def _status(value: Any) -> str:
    raw = getattr(value, "value", value)
    status = str(raw or "QUEUED").upper()
    return {
        "COMPLETE": "SUCCEEDED",
        "COMPLETED": "SUCCEEDED",
        "SUCCESS": "SUCCEEDED",
        "ERROR": "FAILED",
    }.get(status, status)


def _image_ready(job: Any) -> bool:
    value = getattr(job.image_status, "value", job.image_status)
    return str(value or "").strip().lower() == "ready"


def _resolve_declared_job(name: str, execution_path: str) -> Any | None:
    from mainsequence.client import Job

    jobs = list(Job.filter(name=name, timeout=60))
    if not jobs:
        return None
    if len(jobs) > 1:
        raise RuntimeError(f"More than one branch Job is named {name!r}.")
    job = jobs[0]
    if job.execution_path != execution_path:
        raise RuntimeError(f"The {name!r} Job does not run {execution_path!r}.")
    return job


def resolve_configuration_job(kind: ConfigurationKind) -> Any | None:
    """Return this branch's declared Job for ``kind``, or None until a push creates it."""
    spec = JOB_SPECS[kind]
    return _resolve_declared_job(spec.name, spec.execution_path)


def resolve_dispatcher_job(kind: ConfigurationKind) -> Any | None:
    """Return the dispatcher that holds the schedule of ``kind``, or None until a push creates it."""
    spec = JOB_SPECS[kind]
    return _resolve_declared_job(spec.dispatcher_name, spec.dispatcher_execution_path)


def require_configuration_job(kind: ConfigurationKind) -> Any:
    """Return the declared Job for ``kind`` once it exists and its image is ready."""
    spec = JOB_SPECS[kind]
    job = resolve_configuration_job(kind)
    if job is None:
        raise ValueError(
            f"The {spec.name!r} Job does not exist on this branch yet; a push of "
            f"{WORKFLOW_PATH} creates it."
        )
    if not _image_ready(job):
        raise ValueError(f"The {spec.name!r} Job image is not ready.")
    return job


def configuration_command_args(configuration_uid: Any) -> list[str]:
    """Return the per-run arguments that select one configuration."""
    return [
        CONFIGURATION_UID_ARGUMENT,
        _canonical_uid(configuration_uid, label="Configuration UID"),
    ]


def configuration_uid_from_command_args(command_args: Sequence[Any] | None) -> str | None:
    """Return the configuration a JobRun's arguments select, or None."""
    values = [str(value) for value in (command_args or [])]
    try:
        value = values[values.index(CONFIGURATION_UID_ARGUMENT) + 1]
    except (ValueError, IndexError):
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def _shape_run(run: Any) -> ConfigurationJobRun:
    command_args = [str(value) for value in (run.command_args or [])]
    observability = run.observability
    status = _status(run.status)
    return ConfigurationJobRun(
        uid=str(run.uid),
        job_uid=str(run.job_uid),
        job_name=str(run.job_name or ""),
        configuration_uid=configuration_uid_from_command_args(command_args),
        status=status,
        execution_start=run.execution_start,
        execution_end=run.execution_end,
        commit_hash=run.commit_hash,
        runtime_image_uid=str(run.runtime_image_uid) if run.runtime_image_uid else None,
        runtime_image_digest=run.runtime_image_digest,
        command_args=command_args,
        logs_url=observability.application_logs_url if observability else None,
        failure_message=(
            f"The {status.lower()} JobRun did not complete." if status == "FAILED" else None
        ),
    )


def _recent_job_runs(job_uid: Any) -> Iterator[Any]:
    from mainsequence.client import JobRun

    return JobRun.iter_filter(job__uid=str(job_uid), max_items=RUN_SCAN_LIMIT, timeout=60)


def _latest_runs(job: Any, wanted: set[str]) -> dict[str, ConfigurationJobRun]:
    latest: dict[str, ConfigurationJobRun] = {}
    if not wanted:
        return latest
    for run in _recent_job_runs(job.uid):
        configuration_uid = configuration_uid_from_command_args(run.command_args)
        if configuration_uid in wanted and configuration_uid not in latest:
            latest[configuration_uid] = _shape_run(run)
            if len(latest) == len(wanted):
                break
    return latest


def configuration_job_state(
    kind: ConfigurationKind, configuration_uids: Iterable[Any]
) -> ConfigurationJobState:
    """Resolve the kind's Job, its dispatcher and the newest run of each listed configuration."""
    wanted = {_canonical_uid(value, label="Configuration UID") for value in configuration_uids}
    job = resolve_configuration_job(kind)
    latest = _latest_runs(job, wanted) if job is not None else {}
    return ConfigurationJobState(
        job=job, latest_runs=latest, dispatcher=resolve_dispatcher_job(kind)
    )


def list_configuration_runs(
    configuration: Any, *, kind: ConfigurationKind, limit: int = 25
) -> list[ConfigurationJobRun]:
    """Return the configuration's newest runs, newest first."""
    job = resolve_configuration_job(kind)
    if job is None:
        return []
    target = _canonical_uid(configuration.uid, label="Configuration UID")
    result: list[ConfigurationJobRun] = []
    for run in _recent_job_runs(job.uid):
        if configuration_uid_from_command_args(run.command_args) == target:
            result.append(_shape_run(run))
            if len(result) >= limit:
                break
    return result


def get_configuration_job_run(job_run_uid: Any) -> ConfigurationJobRun | None:
    """Return a run of this branch's signal or portfolio Job, or None for any other run."""
    from mainsequence.client import JobRun

    rows = list(JobRun.filter(uid=_canonical_uid(job_run_uid, label="JobRun UID"), timeout=60))
    if not rows:
        return None
    if len(rows) > 1:
        raise RuntimeError(f"JobRun {job_run_uid!s} resolved more than once.")
    run = rows[0]
    spec = next((value for value in JOB_SPECS.values() if value.name == run.job_name), None)
    if spec is None or not run.job_uid:
        return None
    job = resolve_configuration_job(spec.kind)
    if job is None or str(job.uid) != str(run.job_uid):
        return None
    return _shape_run(run)


def _start_run(job: Any, configuration_uid: str) -> JobSubmission:
    payload = job.run_job(timeout=60, command_args=configuration_command_args(configuration_uid))
    run_uid = payload.get("uid") or payload.get("job_run_uid")
    if not run_uid:
        raise RuntimeError("Main Sequence accepted the Job without returning a JobRun UID.")
    return JobSubmission(
        configuration_uid, str(job.uid), str(run_uid), _status(payload.get("status"))
    )


def launch_configuration_job(configuration: Any, *, kind: ConfigurationKind) -> JobSubmission:
    """Start one run of the kind's Job for ``configuration``."""
    job = require_configuration_job(kind)
    configuration_uid = _canonical_uid(configuration.uid, label="Configuration UID")
    latest = _latest_runs(job, {configuration_uid}).get(configuration_uid)
    if latest is not None and latest.status in RUNNING_JOB_STATUSES:
        raise ValueError(f"{kind.title()} configuration already has a pending or running JobRun.")
    return _start_run(job, configuration_uid)


def launch_signal_job(configuration_uid: Any) -> JobSubmission:
    configuration = get_signal_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    return launch_configuration_job(configuration, kind="signal")


def _require_portfolio_preflight(configuration_uid: Any) -> None:
    from src.portfolios.execution import preflight_portfolio_configuration

    preflight = preflight_portfolio_configuration(configuration_uid)
    if not preflight.allowed:
        raise ValueError("Portfolio preflight is blocked: " + "; ".join(preflight.blockers))


def launch_portfolio_job(configuration_uid: Any) -> JobSubmission:
    configuration = get_portfolio_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Portfolio configuration {configuration_uid!s} does not exist.")
    _require_portfolio_preflight(configuration.uid)
    return launch_configuration_job(configuration, kind="portfolio")


def _set_signal_scheduled(configuration_uid: Any, *, scheduled: bool) -> Any:
    configuration = get_signal_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    return update_signal_configuration(configuration.uid, scheduled=scheduled)


def pause_signal_job(configuration_uid: Any) -> Any:
    """Leave the configuration out of the signal Job's scheduled run."""
    return _set_signal_scheduled(configuration_uid, scheduled=False)


def resume_signal_job(configuration_uid: Any) -> Any:
    """Include the configuration in the signal Job's scheduled run again."""
    return _set_signal_scheduled(configuration_uid, scheduled=True)


def reconcile_signal_job(configuration_uid: Any) -> Any:
    """Ensure the configuration's signal metadata; the Job itself is workflow-owned."""
    configuration = get_signal_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    ensure_signal_metadata(configuration)
    return get_signal_configuration(configuration.uid)


def _active_configuration_uids(job: Any) -> set[str]:
    active: set[str] = set()
    for run in _recent_job_runs(job.uid):
        configuration_uid = configuration_uid_from_command_args(run.command_args)
        if configuration_uid is not None and _status(run.status) in RUNNING_JOB_STATUSES:
            active.add(configuration_uid)
    return active


def dispatch_scheduled_configurations(kind: ConfigurationKind) -> dict[str, Any]:
    """Start one run of the kind's Job per scheduled configuration: all the dispatcher does.

    The dispatcher's scheduled run calls this; it holds ``runner`` on the kind's Job. A
    configuration with a pending or running run is skipped, and so is a portfolio whose
    preflight is blocked. One failed start does not stop the others.
    """
    job = require_configuration_job(kind)
    configurations = (
        scheduled_signal_configurations()
        if kind == "signal"
        else scheduled_portfolio_configurations()
    )
    active = _active_configuration_uids(job)
    launched: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    for configuration in configurations:
        configuration_uid = _canonical_uid(configuration.uid, label="Configuration UID")
        if configuration_uid in active:
            skipped.append(
                {"configuration_uid": configuration_uid, "reason": "pending or running JobRun"}
            )
            continue
        # One configuration's failure must not stop the others.
        try:
            if kind == "portfolio":
                _require_portfolio_preflight(configuration_uid)
        except ValueError as exc:
            skipped.append({"configuration_uid": configuration_uid, "reason": str(exc)})
            continue
        except Exception as exc:
            failed.append({"configuration_uid": configuration_uid, "error": repr(exc)})
            continue
        try:
            submission = _start_run(job, configuration_uid)
        except Exception as exc:
            failed.append({"configuration_uid": configuration_uid, "error": repr(exc)})
            continue
        launched.append(
            {"configuration_uid": configuration_uid, "job_run_uid": submission.job_run_uid}
        )
    return {
        "kind": kind,
        "job_uid": str(job.uid),
        "scheduled_configurations": len(configurations),
        "launched": launched,
        "skipped": skipped,
        "failed": failed,
    }


def _configuration_uid_argument(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("configuration UID must be a valid UUID") from exc


def build_job_argument_parser(kind: ConfigurationKind) -> argparse.ArgumentParser:
    """Arguments of the kind's Job: exactly one configuration to execute."""
    spec = JOB_SPECS[kind]
    parser = argparse.ArgumentParser(
        prog=spec.execution_path,
        description=f"Run one {kind} configuration as the {spec.name!r} Job.",
    )
    parser.add_argument(
        CONFIGURATION_UID_ARGUMENT,
        dest="configuration_uid",
        type=_configuration_uid_argument,
        required=True,
        help=f"Execute this {kind} configuration.",
    )
    return parser


def build_dispatcher_argument_parser(kind: ConfigurationKind) -> argparse.ArgumentParser:
    """Arguments of the kind's dispatcher: its scheduled run's ``--scheduled`` and nothing else."""
    spec = JOB_SPECS[kind]
    parser = argparse.ArgumentParser(
        prog=spec.dispatcher_execution_path,
        description=f"Start one {spec.name!r} run per scheduled {kind} configuration.",
    )
    parser.add_argument(
        SCHEDULED_ARGUMENT,
        action="store_true",
        required=True,
        help=f"Start one run per scheduled {kind} configuration (the dispatcher's scheduled run).",
    )
    return parser


def run_dispatcher_job(
    kind: ConfigurationKind, argv: Sequence[str] | None = None
) -> dict[str, Any]:
    """Entry point of the kind's dispatcher Job: the scheduled dispatch."""
    build_dispatcher_argument_parser(kind).parse_args(argv)
    return dispatch_scheduled_configurations(kind)


def run_configuration_job(
    kind: ConfigurationKind, argv: Sequence[str] | None = None
) -> dict[str, Any]:
    """Entry point of the kind's Job: execute the configuration ``--configuration-uid`` selects."""
    args = build_job_argument_parser(kind).parse_args(argv)
    if kind == "signal":
        from src.portfolios.signal_execution import execute_signal_configuration

        result = execute_signal_configuration(args.configuration_uid)
    else:
        from src.portfolios.execution import execute_portfolio_configuration

        result = execute_portfolio_configuration(args.configuration_uid)
    return {
        **result.summary(),
        "configuration_uid": args.configuration_uid,
        "job_run_uid": os.getenv("JOB_RUN_UID"),
    }


__all__ = [
    "CONFIGURATION_UID_ARGUMENT",
    "ConfigurationJobRun",
    "ConfigurationJobSpec",
    "ConfigurationJobState",
    "JOB_SPECS",
    "JobSubmission",
    "PORTFOLIO_DISPATCHER_EXECUTION_PATH",
    "PORTFOLIO_DISPATCHER_JOB_NAME",
    "PORTFOLIO_EXECUTION_PATH",
    "PORTFOLIO_JOB_NAME",
    "SCHEDULED_ARGUMENT",
    "SIGNAL_DISPATCHER_EXECUTION_PATH",
    "SIGNAL_DISPATCHER_JOB_NAME",
    "SIGNAL_EXECUTION_PATH",
    "SIGNAL_JOB_NAME",
    "WORKFLOW_PATH",
    "build_dispatcher_argument_parser",
    "build_job_argument_parser",
    "configuration_command_args",
    "configuration_job_state",
    "configuration_uid_from_command_args",
    "dispatch_scheduled_configurations",
    "get_configuration_job_run",
    "launch_configuration_job",
    "launch_portfolio_job",
    "launch_signal_job",
    "list_configuration_runs",
    "pause_signal_job",
    "reconcile_signal_job",
    "require_configuration_job",
    "resolve_configuration_job",
    "resolve_dispatcher_job",
    "resume_signal_job",
    "run_configuration_job",
    "run_dispatcher_job",
]
