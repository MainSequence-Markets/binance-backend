"""Dedicated Main Sequence Job lifecycle for ADR 0013 configurations."""

from __future__ import annotations

import datetime as dt
import os
import uuid
from dataclasses import dataclass
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.portfolios.configurations import (
    assert_signal_configuration_deletable,
    create_portfolio_configuration,
    create_signal_configuration,
    delete_portfolio_configuration,
    delete_signal_configuration,
    ensure_signal_metadata,
    get_portfolio_configuration,
    get_portfolio_configuration_by_job_uid,
    get_signal_configuration,
    get_signal_configuration_by_job_uid,
    update_portfolio_configuration,
    update_signal_configuration,
)

SIGNAL_EXECUTION_PATH = "src/jobs/run_binance_market_cap_signal.py"
PORTFOLIO_EXECUTION_PATH = "src/jobs/run_binance_market_cap_portfolio.py"
RUNNING_JOB_STATUSES = frozenset({"PENDING", "QUEUED", "RUNNING", "STARTED"})


@dataclass(frozen=True, slots=True)
class JobSettings:
    schedule_type: Literal["interval", "crontab"]
    schedule_every: int | None
    schedule_period: str | None
    schedule_expression: str | None
    schedule_timezone: str | None
    schedule_start_time: dt.datetime | None
    cpu_request: str
    memory_request: str
    max_runtime_seconds: int
    spot: bool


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
    status: str
    execution_start: Any | None
    execution_end: Any | None
    commit_hash: str | None
    runtime_image_uid: str | None
    runtime_image_digest: str | None
    logs_url: str | None
    failure_message: str | None


def _canonical_uid(value: Any, *, label: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError as exc:
        raise ValueError(f"{label} must be a valid UUID.") from exc


def _current_environment_uid() -> str:
    from mainsequence.code_repository_context import resolve_organization_environment_uid

    return resolve_organization_environment_uid("Binance market-cap portfolio Job operation")


def normalize_job_settings(
    *,
    schedule_type: str,
    schedule_every: int | None = None,
    schedule_period: str | None = None,
    schedule_expression: str | None = None,
    schedule_timezone: str | None = None,
    schedule_start_time: dt.datetime | None = None,
    cpu_request: str | int | float = "0.25",
    memory_request: str | int | float = "0.5",
    max_runtime_seconds: int = 3600,
    spot: bool = False,
) -> JobSettings:
    from mainsequence.client.compute_validation import validate_and_normalize_compute_fields
    from mainsequence.client.models_helpers import CrontabSchedule, IntervalSchedule

    kind = str(schedule_type).strip().lower()
    start = schedule_start_time
    if start is not None:
        if start.tzinfo is None:
            raise ValueError("schedule_start_time must include a timezone.")
        start = start.astimezone(dt.UTC)
    if kind == "interval":
        if schedule_timezone is not None or schedule_expression is not None:
            raise ValueError("Interval schedules do not accept cron expression or timezone.")
        schedule = IntervalSchedule(
            every=schedule_every,
            period=str(schedule_period or "").strip().lower(),
            start_time=start,
        )
        every, period, expression, timezone = schedule.every, schedule.period, None, None
    elif kind == "crontab":
        expression = " ".join(str(schedule_expression or "").split())
        schedule = CrontabSchedule(expression=expression, start_time=start)
        timezone = str(schedule_timezone or "UTC").strip()
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("schedule_timezone must be a valid IANA timezone.") from exc
        every, period = None, None
    else:
        raise ValueError("schedule_type must be interval or crontab.")
    compute = validate_and_normalize_compute_fields(
        cpu_request=cpu_request,
        memory_request=memory_request,
        gpu_request=None,
        gpu_type=None,
        require_cpu_and_memory=True,
        output_format="decimal",
    )
    if int(max_runtime_seconds) <= 0:
        raise ValueError("max_runtime_seconds must be positive.")
    return JobSettings(
        schedule_type=kind,  # type: ignore[arg-type]
        schedule_every=every,
        schedule_period=period,
        schedule_expression=expression,
        schedule_timezone=timezone,
        schedule_start_time=start,
        cpu_request=str(compute["cpu_request"]),
        memory_request=str(compute["memory_request"]),
        max_runtime_seconds=int(max_runtime_seconds),
        spot=bool(spot),
    )


def _schedule_patch(settings: JobSettings) -> dict[str, Any]:
    if settings.schedule_type == "interval":
        payload: dict[str, Any] = {
            "schedule_type": "interval",
            "every": settings.schedule_every,
            "period": settings.schedule_period,
        }
    else:
        minute, hour, day_of_month, month_of_year, day_of_week = str(
            settings.schedule_expression
        ).split()
        payload = {
            "schedule_type": "crontab",
            "minute": minute,
            "hour": hour,
            "day_of_month": day_of_month,
            "month_of_year": month_of_year,
            "day_of_week": day_of_week,
            "timezone": settings.schedule_timezone,
        }
    if settings.schedule_start_time is not None:
        payload["start_time"] = settings.schedule_start_time.isoformat()
    payload["one_off"] = False
    return payload


def _job(configuration: Any, *, kind: str) -> Any | None:
    from mainsequence.client import Job

    if configuration.job_uid is None:
        return None
    rows = list(Job.filter(uid=str(configuration.job_uid), timeout=60))
    if len(rows) > 1:
        raise RuntimeError(f"Job {configuration.job_uid!s} resolved more than once.")
    job = rows[0] if rows else None
    if job is not None:
        expected = SIGNAL_EXECUTION_PATH if kind == "signal" else PORTFOLIO_EXECUTION_PATH
        if job.execution_path != expected:
            raise RuntimeError(f"Linked Job {job.uid!s} does not use {expected!r}.")
    return job


def _job_name(configuration: Any, *, kind: str) -> str:
    prefix = "Binance Market Cap Signal" if kind == "signal" else "Binance Market Cap Portfolio"
    suffix = str(configuration.uid).split("-", 1)[0]
    return f"{prefix} — {configuration.name}"[:205] + f" [{suffix}]"


def _job_description(configuration: Any, *, kind: str) -> str:
    detail = configuration.description or f"Dedicated Binance {kind} update."
    return f"{detail} Configuration UID: {configuration.uid!s}."


def provision_configuration_job(
    configuration: Any,
    *,
    kind: Literal["signal", "portfolio"],
    settings: JobSettings | None,
) -> Any:
    from mainsequence.client import Job

    _current_environment_uid()
    job = _job(configuration, kind=kind)
    if job is None:
        execution_path = SIGNAL_EXECUTION_PATH if kind == "signal" else PORTFOLIO_EXECUTION_PATH
        job = Job.create(
            name=_job_name(configuration, kind=kind),
            description=_job_description(configuration, kind=kind),
            execution_path=execution_path,
            task_schedule=None,
            cpu_request=settings.cpu_request if settings else "0.25",
            memory_request=settings.memory_request if settings else "0.5",
            spot=settings.spot if settings else False,
            max_runtime_seconds=settings.max_runtime_seconds if settings else 3600,
            automatic_deployment=True,
            timeout=60,
        )
        if kind == "signal":
            configuration = update_signal_configuration(configuration.uid, job_uid=job.uid)
        else:
            configuration = update_portfolio_configuration(configuration.uid, job_uid=job.uid)
    patch: dict[str, Any] = {
        "name": _job_name(configuration, kind=kind),
        "description": _job_description(configuration, kind=kind),
        "automatic_deployment": True,
    }
    if settings is not None:
        patch.update(
            {
                "cpu_request": settings.cpu_request,
                "memory_request": settings.memory_request,
                "spot": settings.spot,
                "max_runtime_seconds": settings.max_runtime_seconds,
                "create_schedule": True,
                "schedule": _schedule_patch(settings),
            }
        )
    return job.patch(**patch)


def create_signal_job(*, job_settings: JobSettings, **configuration_values: Any) -> Any:
    configuration = create_signal_configuration(**configuration_values)
    provision_configuration_job(configuration, kind="signal", settings=job_settings)
    return get_signal_configuration(configuration.uid)


def create_portfolio_job(*, job_settings: JobSettings, **configuration_values: Any) -> Any:
    configuration = create_portfolio_configuration(**configuration_values)
    provision_configuration_job(configuration, kind="portfolio", settings=job_settings)
    return get_portfolio_configuration(configuration.uid)


def reconcile_signal_job(configuration_uid: Any, *, settings: JobSettings | None = None) -> Any:
    configuration = get_signal_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    ensure_signal_metadata(configuration)
    provision_configuration_job(configuration, kind="signal", settings=settings)
    return get_signal_configuration(configuration.uid)


def pause_signal_job(configuration_uid: Any) -> Any:
    configuration = get_signal_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    job = _job(configuration, kind="signal")
    if job is None:
        raise ValueError("Signal configuration has no linked Job.")
    return job.patch(create_schedule=False)


def resume_signal_job(configuration_uid: Any, *, settings: JobSettings) -> Any:
    configuration = get_signal_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    return provision_configuration_job(configuration, kind="signal", settings=settings)


def delete_signal_job(configuration_uid: Any) -> dict[str, Any]:
    configuration = get_signal_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    assert_signal_configuration_deletable(configuration)
    job = _job(configuration, kind="signal")
    if job is not None:
        job.delete(timeout=60)
    storage_result = delete_signal_configuration(configuration.uid)
    return {
        "configuration_uid": str(configuration.uid),
        "job_uid": str(configuration.job_uid) if configuration.job_uid else None,
        "deleted": True,
        "storage_result": storage_result,
    }


def delete_portfolio_job(configuration_uid: Any) -> dict[str, Any]:
    configuration = get_portfolio_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Portfolio configuration {configuration_uid!s} does not exist.")
    job = _job(configuration, kind="portfolio")
    if job is not None:
        job.delete(timeout=60)
    storage_result = delete_portfolio_configuration(configuration.uid)
    return {
        "configuration_uid": str(configuration.uid),
        "job_uid": str(configuration.job_uid) if configuration.job_uid else None,
        "deleted": True,
        "storage_result": storage_result,
    }


def _status(value: Any) -> str:
    raw = getattr(value, "value", value)
    status = str(raw or "QUEUED").upper()
    return {"COMPLETE": "SUCCEEDED", "COMPLETED": "SUCCEEDED", "ERROR": "FAILED"}.get(
        status, status
    )


def list_configuration_runs(configuration: Any, *, limit: int = 25) -> list[ConfigurationJobRun]:
    from mainsequence.client import JobRun

    if configuration.job_uid is None:
        return []
    rows = list(JobRun.filter(job__uid=str(configuration.job_uid), timeout=60))
    rows.sort(
        key=lambda run: run.execution_start or dt.datetime.min.replace(tzinfo=dt.UTC),
        reverse=True,
    )
    result: list[ConfigurationJobRun] = []
    for run in rows[:limit]:
        observability = run.observability
        status = _status(run.status)
        result.append(
            ConfigurationJobRun(
                uid=str(run.uid),
                job_uid=str(run.job_uid),
                job_name=str(run.job_name or ""),
                status=status,
                execution_start=run.execution_start,
                execution_end=run.execution_end,
                commit_hash=run.commit_hash,
                runtime_image_uid=str(run.runtime_image_uid) if run.runtime_image_uid else None,
                runtime_image_digest=run.runtime_image_digest,
                logs_url=observability.application_logs_url if observability else None,
                failure_message=(
                    f"The {status.lower()} JobRun did not complete." if status == "FAILED" else None
                ),
            )
        )
    return result


def get_configuration_job_run(
    job_run_uid: Any,
) -> tuple[str, ConfigurationJobRun] | None:
    """Return an owned Signal or Portfolio JobRun and its configuration UID."""
    from mainsequence.client import JobRun

    rows = list(JobRun.filter(uid=_canonical_uid(job_run_uid, label="JobRun UID"), timeout=60))
    if not rows:
        return None
    if len(rows) > 1:
        raise RuntimeError(f"JobRun {job_run_uid!s} resolved more than once.")
    run = rows[0]
    if not run.job_uid:
        return None
    signal = get_signal_configuration_by_job_uid(run.job_uid)
    portfolio = get_portfolio_configuration_by_job_uid(run.job_uid)
    matches = [value for value in (signal, portfolio) if value is not None]
    if not matches:
        return None
    if len(matches) > 1:
        raise RuntimeError(f"Job {run.job_uid!s} owns multiple workflow configurations.")
    observability = run.observability
    status = _status(run.status)
    shaped = ConfigurationJobRun(
        uid=str(run.uid),
        job_uid=str(run.job_uid),
        job_name=str(run.job_name or ""),
        status=status,
        execution_start=run.execution_start,
        execution_end=run.execution_end,
        commit_hash=run.commit_hash,
        runtime_image_uid=(str(run.runtime_image_uid) if run.runtime_image_uid else None),
        runtime_image_digest=run.runtime_image_digest,
        logs_url=(observability.application_logs_url if observability else None),
        failure_message=(
            f"The {status.lower()} JobRun did not complete." if status == "FAILED" else None
        ),
    )
    return str(matches[0].uid), shaped


def launch_configuration_job(
    configuration: Any, *, kind: Literal["signal", "portfolio"]
) -> JobSubmission:
    job = _job(configuration, kind=kind)
    if job is None:
        raise ValueError(f"{kind.title()} configuration has no linked Job.")
    image_status = getattr(
        getattr(job, "image_status", None), "value", getattr(job, "image_status", None)
    )
    if str(image_status or "").lower() != "ready":
        raise ValueError(f"{kind.title()} Job image is not ready.")
    recent = list_configuration_runs(configuration, limit=1)
    if recent and recent[0].status in RUNNING_JOB_STATUSES:
        raise ValueError(f"{kind.title()} Job already has a pending or running execution.")
    payload = job.run_job(timeout=60)
    run_uid = payload.get("uid") or payload.get("job_run_uid")
    if not run_uid:
        raise RuntimeError("Main Sequence accepted the Job without returning a JobRun UID.")
    return JobSubmission(
        str(configuration.uid), str(job.uid), str(run_uid), _status(payload.get("status"))
    )


def launch_signal_job(configuration_uid: Any) -> JobSubmission:
    configuration = get_signal_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    return launch_configuration_job(configuration, kind="signal")


def launch_portfolio_job(configuration_uid: Any) -> JobSubmission:
    configuration = get_portfolio_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Portfolio configuration {configuration_uid!s} does not exist.")
    return launch_configuration_job(configuration, kind="portfolio")


def _resolve_current_configuration(
    *, kind: Literal["signal", "portfolio"], job_run_uid: Any = None
) -> tuple[Any, Any]:
    from mainsequence.client import JobRun

    raw_uid = str(job_run_uid or os.getenv("JOB_RUN_UID") or "").strip()
    if not raw_uid:
        raise RuntimeError("JOB_RUN_UID is required for this Job launcher.")
    rows = list(JobRun.filter(uid=_canonical_uid(raw_uid, label="JOB_RUN_UID"), timeout=60))
    if len(rows) != 1 or not rows[0].job_uid:
        raise RuntimeError("JOB_RUN_UID did not resolve exactly one owned JobRun.")
    run = rows[0]
    configuration = (
        get_signal_configuration_by_job_uid(run.job_uid)
        if kind == "signal"
        else get_portfolio_configuration_by_job_uid(run.job_uid)
    )
    if configuration is None:
        raise RuntimeError(f"Job {run.job_uid!s} has no {kind} configuration.")
    if (
        run.organization_environment_uid
        and str(run.organization_environment_uid) != _current_environment_uid()
    ):
        raise RuntimeError(
            "The JobRun Environment does not match the runtime repository Environment."
        )
    return configuration, run


def execute_current_signal_job(*, job_run_uid: Any = None) -> dict[str, Any]:
    from src.portfolios.signal_execution import execute_signal_configuration

    configuration, run = _resolve_current_configuration(kind="signal", job_run_uid=job_run_uid)
    result = execute_signal_configuration(configuration.uid)
    return {**result.summary(), "job_run_uid": str(run.uid)}


def execute_current_portfolio_job(*, job_run_uid: Any = None) -> dict[str, Any]:
    from src.portfolios.execution import execute_portfolio_configuration

    configuration, run = _resolve_current_configuration(kind="portfolio", job_run_uid=job_run_uid)
    result = execute_portfolio_configuration(configuration.uid)
    return {**result.summary(), "job_run_uid": str(run.uid)}


__all__ = [
    "ConfigurationJobRun",
    "JobSettings",
    "JobSubmission",
    "PORTFOLIO_EXECUTION_PATH",
    "SIGNAL_EXECUTION_PATH",
    "create_portfolio_job",
    "create_signal_job",
    "delete_portfolio_job",
    "delete_signal_job",
    "execute_current_portfolio_job",
    "execute_current_signal_job",
    "get_configuration_job_run",
    "launch_portfolio_job",
    "launch_signal_job",
    "list_configuration_runs",
    "normalize_job_settings",
    "pause_signal_job",
    "provision_configuration_job",
    "reconcile_signal_job",
    "resume_signal_job",
]
