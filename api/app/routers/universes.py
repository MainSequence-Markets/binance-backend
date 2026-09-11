from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from ..errors import api_http_error, not_found
from ..schemas import (
    BulkActionRequest,
    ResourceCollection,
    ResourceDiscoveryResponse,
    UniverseCreateRequest,
    UniverseResponse,
    UniverseUpdateRequest,
)
from ..services.common import resource_discovery, validate_ordering, validate_page_window
from ..services.universes import (
    create_universe,
    get_universe,
    list_universe_assets,
    list_universes,
    remove_universe,
    run_universe,
    set_universe_active,
    update_universe,
)

router = APIRouter(prefix="/v1/universes", tags=["Universes"])


def _bulk_preflight(request: BulkActionRequest, *, action: str) -> dict[str, Any]:
    missing = [uid for uid in request.selection.uids if get_universe(uid) is None]
    return {
        "contract": "command-center.bulk_action_preflight@v1",
        "allowed": not missing,
        "detail": (
            f"Selected Universes are ready for {action}."
            if not missing
            else "One or more Asset Universes do not exist."
        ),
        "matched_count": len(request.selection.uids) - len(missing),
        "blockers": [f"Missing Asset Universe: {uid}" for uid in missing],
        "warnings": [],
    }


@router.get("", response_model=ResourceCollection)
def universes_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
    active: bool | None = None,
    ordering: str = "display_name",
) -> ResourceCollection:
    validate_page_window(limit=limit, offset=offset)
    validate_ordering(ordering, allowed_fields={"display_name", "top_n", "updated_at"})
    try:
        return list_universes(
            limit=limit, offset=offset, search=search, active=active, ordering=ordering
        )
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/discovery", response_model=ResourceDiscoveryResponse)
def universes_discovery() -> ResourceDiscoveryResponse:
    return resource_discovery(
        resource_id="binance-universes",
        label="Binance Asset Universes",
        item_label="universe",
        identity_fields=["uid"],
        searchable_fields=["name", "display_name", "provider"],
        filterable_fields=["is_active"],
        filter_types={"is_active": "boolean"},
        orderable_fields=["display_name", "top_n", "updated_at"],
        columns=[
            {"id": "display_name", "header": "Universe", "hideable": False},
            {"id": "provider", "header": "Provider"},
            {"id": "top_n", "header": "Top N", "data_type": "number"},
            {"id": "asset_count", "header": "Assets", "data_type": "number"},
            {"id": "is_active", "header": "Active", "data_type": "boolean"},
            {"id": "updated_at", "header": "Updated", "data_type": "datetime"},
        ],
    )


@router.post("/run", response_model=dict[str, Any])
def universes_run(request: BulkActionRequest = Body(...)):
    execute = bool(request.options.get("execute", False))
    unknown = set(request.options) - {"execute"}
    if unknown:
        from ..errors import bad_request

        raise bad_request(f"Unsupported Universe Run options: {', '.join(sorted(unknown))}.")
    try:
        return {
            "results": [run_universe(uid, execute=execute) for uid in request.selection.uids],
            "executed": execute,
        }
    except Exception as exc:
        raise api_http_error(exc) from exc


def _lifecycle_action(request: BulkActionRequest, *, action: str):
    preflight = _bulk_preflight(request, action=action)
    if not preflight["allowed"]:
        raise HTTPException(status_code=409, detail=preflight)
    try:
        if action == "remove":
            results = [remove_universe(uid) for uid in request.selection.uids]
        else:
            results = [
                set_universe_active(uid, active=action == "activate")
                for uid in request.selection.uids
            ]
        return {"results": results}
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/activate", response_model=dict[str, Any])
def universes_activate(request: BulkActionRequest = Body(...)):
    return _lifecycle_action(request, action="activate")


@router.post("/deactivate", response_model=dict[str, Any])
def universes_deactivate(request: BulkActionRequest = Body(...)):
    return _lifecycle_action(request, action="deactivate")


@router.post("/remove", response_model=dict[str, Any])
def universes_remove(request: BulkActionRequest = Body(...)):
    return _lifecycle_action(request, action="remove")


@router.post("", response_model=UniverseResponse, status_code=201)
def universe_create(request: UniverseCreateRequest = Body(...)):
    try:
        return create_universe(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{universe_uid}", response_model=UniverseResponse)
def universe_get(universe_uid: str):
    item = get_universe(universe_uid)
    if item is None:
        raise not_found("Asset Universe not found.")
    return item


@router.patch("/{universe_uid}", response_model=UniverseResponse)
def universe_update(universe_uid: str, request: UniverseUpdateRequest = Body(...)):
    try:
        return update_universe(universe_uid, request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.delete("/{universe_uid}", response_model=dict[str, Any])
def universe_delete(universe_uid: str):
    try:
        return remove_universe(universe_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{universe_uid}/assets", response_model=ResourceCollection)
def universe_assets(
    universe_uid: str,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    validate_page_window(limit=limit, offset=offset)
    try:
        return list_universe_assets(universe_uid, limit=limit, offset=offset)
    except Exception as exc:
        raise api_http_error(exc) from exc
