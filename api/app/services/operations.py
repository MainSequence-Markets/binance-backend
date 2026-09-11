"""API shaping for owned Main Sequence Signal and Portfolio JobRuns."""

from __future__ import annotations

from dataclasses import asdict

from src.operations.portfolio_jobs import get_configuration_job_run

from ..schemas import JobRunStatusResponse


def get_job_run(job_run_uid: str) -> JobRunStatusResponse | None:
    result = get_configuration_job_run(job_run_uid)
    if result is None:
        return None
    configuration_uid, run = result
    payload = asdict(run)
    failure_message = payload.pop("failure_message")
    return JobRunStatusResponse(
        **payload,
        configuration_uid=configuration_uid,
        command_args=[],
        error=(
            {
                "code": "job_run_failed",
                "message": failure_message,
                "retryable": False,
            }
            if failure_message
            else None
        ),
    )


__all__ = ["get_job_run"]
