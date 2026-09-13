"""Universe-backed Binance market-cap signal Job API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from ..errors import api_http_error, not_found
from ..portfolio_schemas import JobSettingsRequest, SignalJobCreateRequest, SignalJobUpdateRequest
from ..schemas import ResourceCollection, ResourceDiscoveryResponse
from ..services.common import resource_discovery, validate_ordering, validate_page_window
from ..services.portfolio_resources import (
    create_signal,
    delete_signal,
    get_signal,
    list_signals,
    signal_action,
    signal_observations,
    signal_runs,
    update_signal,
)

router = APIRouter(prefix="/v1/signal-jobs", tags=["Portfolios"])


@router.get("", response_model=ResourceCollection)
def signal_jobs_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
    ordering: str = "name",
):
    validate_page_window(limit=limit, offset=offset)
    validate_ordering(ordering, allowed_fields={"name", "updated_at"})
    try:
        return list_signals(limit=limit, offset=offset, search=search, ordering=ordering)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/discovery", response_model=ResourceDiscoveryResponse, response_model_exclude_none=True)
def signal_jobs_discovery():
    return resource_discovery(
        resource_id="binance-market-cap-signal-jobs",
        label="Binance Market-Cap Signals",
        item_label="signal Job",
        identity_fields=["uid"],
        searchable_fields=["name", "description"],
        orderable_fields=["name", "updated_at"],
        columns=[
            {"id": "name", "header": "Signal", "hideable": False},
            {"id": "signal_uid", "header": "Signal UID"},
            {"id": "lifecycle_state", "header": "State"},
            {"id": "latest_run_status", "header": "Last Run"},
            {"id": "latest_run_at", "header": "Last Run At", "data_type": "datetime"},
        ],
    )


@router.post("", response_model=dict[str, Any], status_code=201)
def signal_job_create(request: SignalJobCreateRequest = Body(...)):
    try:
        return create_signal(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{configuration_uid}", response_model=dict[str, Any])
def signal_job_get(configuration_uid: str):
    item = get_signal(configuration_uid)
    if item is None:
        raise not_found("Signal Job configuration not found.")
    return item


@router.patch("/{configuration_uid}", response_model=dict[str, Any])
def signal_job_update(configuration_uid: str, request: SignalJobUpdateRequest = Body(...)):
    try:
        return update_signal(configuration_uid, request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.delete("/{configuration_uid}", response_model=dict[str, Any])
def signal_job_delete(configuration_uid: str):
    try:
        return delete_signal(configuration_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{configuration_uid}/runs", response_model=list[dict[str, Any]])
def signal_job_runs(configuration_uid: str, limit: int = Query(default=25, ge=1, le=100)):
    try:
        return signal_runs(configuration_uid, limit=limit)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{configuration_uid}/observations", response_model=dict[str, Any])
def signal_job_observations(configuration_uid: str, limit: int = Query(default=100, ge=1, le=1000)):
    try:
        return signal_observations(configuration_uid, limit=limit)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/{configuration_uid}/actions/run", response_model=dict[str, Any], status_code=202)
def signal_job_run(configuration_uid: str):
    try:
        return signal_action(configuration_uid, "run")
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/{configuration_uid}/actions/pause", response_model=dict[str, Any])
def signal_job_pause(configuration_uid: str):
    try:
        return signal_action(configuration_uid, "pause")
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/{configuration_uid}/actions/resume", response_model=dict[str, Any])
def signal_job_resume(configuration_uid: str, job: JobSettingsRequest | None = Body(default=None)):
    try:
        return signal_action(configuration_uid, "resume", job)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/{configuration_uid}/actions/reconcile", response_model=dict[str, Any])
def signal_job_reconcile(
    configuration_uid: str, job: JobSettingsRequest | None = Body(default=None)
):
    try:
        return signal_action(configuration_uid, "reconcile", job)
    except Exception as exc:
        raise api_http_error(exc) from exc


__all__ = ["router"]
