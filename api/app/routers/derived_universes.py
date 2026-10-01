"""Command Center resource API for Derived Universes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from ..errors import api_http_error, not_found
from ..schemas import (
    DerivedUniverseCreateRequest,
    DerivedUniverseResponse,
    DerivedUniverseUpdateRequest,
    ResourceCollection,
    ResourceDiscoveryResponse,
)
from ..services.common import resource_discovery, validate_page_window
from ..services.derived_universes import (
    create_derived,
    derived_assets,
    derived_mappings,
    get_derived,
    list_derived,
    materialize_derived,
    remove_derived,
    update_derived,
)

router = APIRouter(prefix="/v1/derived-universes", tags=["Derived Universes"])


@router.get("", response_model=ResourceCollection)
def derived_universes_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
):
    validate_page_window(limit=limit, offset=offset)
    try:
        return list_derived(limit=limit, offset=offset, search=search)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get(
    "/discovery",
    response_model=ResourceDiscoveryResponse,
    response_model_exclude_none=True,
)
def derived_universes_discovery():
    return resource_discovery(
        resource_id="binance-derived-universes",
        label="Binance Derived Universes",
        item_label="derived universe",
        identity_fields=["uid"],
        searchable_fields=["name"],
        orderable_fields=["name", "updated_at"],
        columns=[
            {"id": "name", "header": "Derived Universe", "hideable": False},
            {"id": "target_type", "header": "Target"},
            {"id": "asset_count", "header": "Assets", "data_type": "number"},
            {"id": "is_locked", "header": "Locked", "data_type": "boolean"},
            {"id": "updated_at", "header": "Updated", "data_type": "datetime"},
        ],
        actions=[],
    )


@router.post("", response_model=DerivedUniverseResponse, status_code=201)
def derived_universe_create(request: DerivedUniverseCreateRequest = Body(...)):
    try:
        return create_derived(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{derived_universe_uid}", response_model=DerivedUniverseResponse)
def derived_universe_get(derived_universe_uid: str):
    item = get_derived(derived_universe_uid)
    if item is None:
        raise not_found("Derived Universe not found.")
    return item


@router.patch("/{derived_universe_uid}", response_model=DerivedUniverseResponse)
def derived_universe_update(
    derived_universe_uid: str,
    request: DerivedUniverseUpdateRequest = Body(...),
):
    try:
        return update_derived(derived_universe_uid, request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.delete("/{derived_universe_uid}", response_model=dict[str, Any])
def derived_universe_delete(derived_universe_uid: str):
    try:
        return remove_derived(derived_universe_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/{derived_universe_uid}/materialize", response_model=dict[str, Any])
def derived_universe_materialize(
    derived_universe_uid: str,
    execute: bool = Query(default=False),
):
    try:
        return materialize_derived(derived_universe_uid, execute=execute)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{derived_universe_uid}/assets", response_model=ResourceCollection)
def derived_universe_asset_list(
    derived_universe_uid: str,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    validate_page_window(limit=limit, offset=offset)
    try:
        return derived_assets(
            derived_universe_uid,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{derived_universe_uid}/mappings", response_model=list[dict[str, Any]])
def derived_universe_mapping_list(
    derived_universe_uid: str,
    active_only: bool = True,
):
    try:
        return derived_mappings(derived_universe_uid, active_only=active_only)
    except Exception as exc:
        raise api_http_error(exc) from exc


__all__ = ["router"]
