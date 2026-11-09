"""Observable execution state: Main Sequence JobRuns and the API's own operations."""

from __future__ import annotations

from fastapi import APIRouter, Response

from ..errors import api_http_error, not_found
from ..identity import request_user_uid
from ..schemas import AccountSyncOperationResponse, JobRunStatusResponse
from ..services.account_sync import get_sync_operation
from ..services.operations import get_job_run

router = APIRouter(prefix="/v1/operations", tags=["Operations"])


@router.get("/job-runs/{job_run_uid}", response_model=JobRunStatusResponse)
def job_run_get(job_run_uid: str) -> JobRunStatusResponse:
    try:
        item = get_job_run(job_run_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc
    if item is None:
        raise not_found("JobRun not found.")
    return item



@router.get("/{operation_uid}", response_model=AccountSyncOperationResponse)
def operation_get(operation_uid: str, response: Response) -> AccountSyncOperationResponse:
    """An ``account_sync`` operation, to the caller that started it; 404 for anyone else."""

    response.headers["Cache-Control"] = "no-store"
    owner_uid = request_user_uid()
    try:
        return get_sync_operation(operation_uid, owner_uid=owner_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


__all__ = ["router"]
