"""API shaping for runs of the workflow-declared Signal and Portfolio Jobs."""

from __future__ import annotations

from dataclasses import asdict

from src.operations.portfolio_jobs import get_configuration_job_run

from ..schemas import JobRunStatusResponse


def get_job_run(job_run_uid: str) -> JobRunStatusResponse | None:
    run = get_configuration_job_run(job_run_uid)
    if run is None:
        return None
    payload = asdict(run)
    failure_message = payload.pop("failure_message")
    return JobRunStatusResponse(
        **payload,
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
