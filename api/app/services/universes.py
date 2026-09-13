"""HTTP-facing AssetUniverse lifecycle services."""

from __future__ import annotations

from src.universes import (
    create_asset_universe_configuration,
    delete_asset_universe,
    get_asset_universe_view,
    list_asset_universe_assets,
    list_asset_universes,
    run_asset_universe,
    set_asset_universe_locked,
    update_asset_universe,
)

from ..schemas import UniverseCreateRequest, UniverseUpdateRequest
from .common import collection_response


def list_universes(
    *, limit: int, offset: int, search: str | None, locked: bool | None, ordering: str
):
    rows, total = list_asset_universes(
        limit=limit,
        offset=offset,
        search=search,
        locked=locked,
        ordering=ordering,
    )
    return collection_response(items=rows, total=total, limit=limit, offset=offset)


def create_universe(request: UniverseCreateRequest):
    return create_asset_universe_configuration(**request.model_dump())


def get_universe(universe_uid: str):
    return get_asset_universe_view(universe_uid)


def update_universe(universe_uid: str, request: UniverseUpdateRequest):
    return update_asset_universe(universe_uid, **request.model_dump(exclude_unset=True))


def list_universe_assets(universe_uid: str, *, limit: int, offset: int):
    rows = list_asset_universe_assets(universe_uid)
    return collection_response(
        items=rows[offset : offset + limit], total=len(rows), limit=limit, offset=offset
    )


def run_universe(universe_uid: str, *, execute: bool):
    return run_asset_universe(universe_uid, execute=execute)


def set_universe_locked(universe_uid: str, *, locked: bool):
    set_asset_universe_locked(universe_uid, is_locked=locked)
    updated = get_asset_universe_view(universe_uid)
    if updated is None:
        raise RuntimeError("Updated Asset Universe could not be read back.")
    return updated


def remove_universe(universe_uid: str):
    return delete_asset_universe(universe_uid)


__all__ = [
    "create_universe",
    "get_universe",
    "list_universe_assets",
    "list_universes",
    "remove_universe",
    "run_universe",
    "set_universe_locked",
    "update_universe",
]
