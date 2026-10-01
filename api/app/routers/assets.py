from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Body, Query, Request, Response, status

from ..errors import api_http_error, not_found
from ..schemas import (
    AssetRegistrationExecuteResponse,
    AssetRegistrationOperationResponse,
    AssetRegistrationOperationStartRequest,
    AssetRegistrationPlanResponse,
    AssetRegistrationRequest,
    ResourceCollection,
    ResourceDiscoveryResponse,
)
from ..services.assets import (
    execute_assets,
    get_asset,
    get_operation,
    list_assets,
    list_currency_assets,
    plan_assets,
    run_operation,
    start_operation,
)
from ..services.common import resource_discovery, validate_ordering, validate_page_window

router = APIRouter(prefix="/v1/assets", tags=["Assets"])


def _request_user_uid(request: Request) -> str | None:
    value = getattr(request.state, "user_uid", None)
    return str(value) if value is not None else None


@router.get("", response_model=ResourceCollection)
def assets_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
    ordering: str = "binance_symbol",
) -> ResourceCollection:
    validate_page_window(limit=limit, offset=offset)
    validate_ordering(ordering, allowed_fields={"binance_symbol", "unique_identifier"})
    try:
        return list_assets(limit=limit, offset=offset, search=search, ordering=ordering)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/discovery", response_model=ResourceDiscoveryResponse, response_model_exclude_none=True)
def assets_discovery() -> ResourceDiscoveryResponse:
    return resource_discovery(
        resource_id="binance-assets",
        label="Registered Binance assets",
        item_label="asset",
        identity_fields=["uid"],
        searchable_fields=["binance_symbol", "display_symbol", "unique_identifier", "asset_type"],
        orderable_fields=["binance_symbol", "unique_identifier"],
        columns=[
            {"id": "uid", "header": "UID", "hideable": False},
            {"id": "binance_symbol", "header": "Binance Symbol", "hideable": False},
            {"id": "display_symbol", "header": "Display Symbol"},
            {"id": "asset_family", "header": "Family"},
            {"id": "asset_kind", "header": "Kind"},
            {"id": "asset_type", "header": "Asset Type"},
            {"id": "status", "header": "Status"},
            {"id": "last_seen_at", "header": "Last Seen", "data_type": "datetime"},
        ],
    )


@router.get("/currencies", response_model=ResourceCollection)
def currency_assets_list(
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
) -> ResourceCollection:
    validate_page_window(limit=limit, offset=offset)
    try:
        return list_currency_assets(limit=limit, offset=offset, search=search)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/registration/plan", response_model=AssetRegistrationPlanResponse)
def asset_registration_plan(
    request: AssetRegistrationRequest = Body(...),
) -> AssetRegistrationPlanResponse:
    try:
        return plan_assets(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/registration/execute", response_model=AssetRegistrationExecuteResponse)
def asset_registration_execute(
    request: AssetRegistrationRequest = Body(...),
) -> AssetRegistrationExecuteResponse:
    try:
        return execute_assets(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post(
    "/registration/operations",
    response_model=AssetRegistrationOperationResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def asset_registration_operation_start(
    operation_request: AssetRegistrationOperationStartRequest,
    background_tasks: BackgroundTasks,
    request: Request,
) -> AssetRegistrationOperationResponse:
    try:
        operation = start_operation(
            action=operation_request.action,
            request=operation_request.request,
            owner_uid=_request_user_uid(request),
        )
    except Exception as exc:
        raise api_http_error(exc) from exc
    background_tasks.add_task(
        run_operation,
        operation.operation_uid,
        action=operation_request.action,
        request=operation_request.request,
    )
    return operation


@router.get(
    "/registration/operations/{operation_uid}",
    response_model=AssetRegistrationOperationResponse,
)
def asset_registration_operation_get(
    operation_uid: str,
    request: Request,
    response: Response,
) -> AssetRegistrationOperationResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        return get_operation(operation_uid, owner_uid=_request_user_uid(request))
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{asset_uid}", response_model=dict[str, Any])
def asset_get(asset_uid: str) -> dict[str, Any]:
    asset = get_asset(asset_uid)
    if asset is None:
        raise not_found("Asset not found.")
    return asset
