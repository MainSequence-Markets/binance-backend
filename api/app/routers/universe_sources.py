from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from ..errors import api_http_error, not_found
from ..schemas import (
    ResourceCollection,
    ResourceDiscoveryResponse,
    UniverseSourceCreateRequest,
    UniverseSourcePreviewResponse,
    UniverseSourceResponse,
    UniverseSourceUpdateRequest,
)
from ..services.common import resource_discovery, validate_ordering, validate_page_window
from ..services.universe_sources import (
    create_source,
    delete_source,
    get_source,
    list_sources,
    preview_source,
    update_source,
)

router = APIRouter(prefix="/v1/universe-sources", tags=["Universe Sources"])


@router.get("", response_model=ResourceCollection)
def universe_sources_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
    enabled: bool | None = None,
    ordering: str = "name",
) -> ResourceCollection:
    validate_page_window(limit=limit, offset=offset)
    validate_ordering(ordering, allowed_fields={"name", "top_n", "updated_at"})
    try:
        return list_sources(
            limit=limit, offset=offset, search=search, enabled=enabled, ordering=ordering
        )
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/discovery", response_model=ResourceDiscoveryResponse, response_model_exclude_none=True)
def universe_sources_discovery() -> ResourceDiscoveryResponse:
    return resource_discovery(
        resource_id="binance-universe-sources",
        label="Binance Universe Sources",
        item_label="universe source",
        identity_fields=["uid"],
        searchable_fields=["name", "source_kind", "provider"],
        filterable_fields=["enabled"],
        filter_types={"enabled": "boolean"},
        orderable_fields=["name", "top_n", "updated_at"],
        columns=[
            {"id": "name", "header": "Name", "hideable": False},
            {"id": "source_kind", "header": "Source Kind"},
            {"id": "provider", "header": "Provider"},
            {"id": "top_n", "header": "Top N", "data_type": "number"},
            {"id": "denomination", "header": "Denomination"},
            {"id": "exclude_stablecoins", "header": "Exclude Stablecoins", "data_type": "boolean"},
            {
                "id": "excluded_currency_symbols",
                "header": "Excluded Currencies",
                "data_type": "list",
            },
            {"id": "enabled", "header": "Enabled", "data_type": "boolean"},
            {"id": "updated_at", "header": "Updated", "data_type": "datetime"},
        ],
    )


@router.post("", response_model=UniverseSourceResponse, status_code=201)
def universe_source_create(request: UniverseSourceCreateRequest = Body(...)):
    try:
        return create_source(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{source_uid}", response_model=UniverseSourceResponse)
def universe_source_get(source_uid: str):
    item = get_source(source_uid)
    if item is None:
        raise not_found("Universe source not found.")
    return item


@router.patch("/{source_uid}", response_model=UniverseSourceResponse)
def universe_source_update(source_uid: str, request: UniverseSourceUpdateRequest = Body(...)):
    try:
        return update_source(source_uid, request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.delete("/{source_uid}", response_model=dict[str, Any])
def universe_source_delete(source_uid: str):
    try:
        return delete_source(source_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/{source_uid}/preview", response_model=UniverseSourcePreviewResponse)
def universe_source_preview(source_uid: str):
    try:
        return preview_source(source_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc
