"""Stored Binance bars configuration API."""

from __future__ import annotations

from fastapi import APIRouter, Body, Query

from ..errors import api_http_error, not_found
from ..portfolio_schemas import (
    BarConfigurationCreateRequest,
    BarConfigurationResolutionResponse,
    BarConfigurationResponse,
    BarConfigurationUpdateRequest,
)
from ..schemas import ResourceCollection, ResourceDiscoveryResponse
from ..services.bar_configurations import (
    create_configuration,
    delete_configuration,
    get_configuration,
    list_configurations,
    resolve_configuration,
    update_configuration,
)
from ..services.common import resource_discovery, validate_ordering, validate_page_window

router = APIRouter(prefix="/v1/market-data/bar-configurations", tags=["Market Data"])


@router.get("", response_model=ResourceCollection)
def configurations_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
    enabled: bool | None = None,
    ordering: str = "name",
) -> ResourceCollection:
    validate_page_window(limit=limit, offset=offset)
    validate_ordering(ordering, allowed_fields={"name", "updated_at", "frequency_id"})
    try:
        return list_configurations(
            limit=limit,
            offset=offset,
            search=search,
            enabled=enabled,
            ordering=ordering,
        )
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/discovery", response_model=ResourceDiscoveryResponse, response_model_exclude_none=True)
def configurations_discovery() -> ResourceDiscoveryResponse:
    return resource_discovery(
        resource_id="binance-bar-configurations",
        label="Binance Bar Configurations",
        item_label="configuration",
        identity_fields=["uid"],
        searchable_fields=["name", "description"],
        filterable_fields=["enabled"],
        filter_types={"enabled": "boolean"},
        orderable_fields=["name", "updated_at", "frequency_id"],
        columns=[
            {"id": "name", "header": "Configuration", "hideable": False},
            {"id": "bar_kind", "header": "Bar Kind"},
            {"id": "frequency_id", "header": "Frequency"},
            {"id": "enabled", "header": "Enabled", "data_type": "boolean"},
            {"id": "updated_at", "header": "Updated", "data_type": "datetime"},
        ],
    )


@router.post("", response_model=BarConfigurationResponse, status_code=201)
def configuration_create(
    request: BarConfigurationCreateRequest = Body(...),
) -> BarConfigurationResponse:
    try:
        return create_configuration(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{configuration_uid}", response_model=BarConfigurationResponse)
def configuration_get(configuration_uid: str) -> BarConfigurationResponse:
    item = get_configuration(configuration_uid)
    if item is None:
        raise not_found("Bar configuration not found.")
    return item


@router.patch("/{configuration_uid}", response_model=BarConfigurationResponse)
def configuration_update(
    configuration_uid: str,
    request: BarConfigurationUpdateRequest = Body(...),
) -> BarConfigurationResponse:
    try:
        return update_configuration(configuration_uid, request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.delete("/{configuration_uid}", response_model=dict)
def configuration_delete(configuration_uid: str) -> dict:
    try:
        return delete_configuration(configuration_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post(
    "/{configuration_uid}/actions/resolve",
    response_model=BarConfigurationResolutionResponse,
)
def configuration_resolve(configuration_uid: str) -> BarConfigurationResolutionResponse:
    try:
        return resolve_configuration(configuration_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


__all__ = ["router"]
