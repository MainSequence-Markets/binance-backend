"""HTTP-facing lifecycle services for first-class Derived Universes."""

from __future__ import annotations

from src.universes import (
    create_derived_universe,
    delete_derived_universe,
    get_derived_universe_view,
    list_derived_universe_assets,
    list_derived_universe_mappings,
    list_derived_universe_views,
    run_derived_universe,
    update_derived_universe,
)

from ..schemas import DerivedUniverseCreateRequest, DerivedUniverseUpdateRequest
from .common import collection_response, json_safe


def list_derived(*, limit: int, offset: int, search: str | None):
    rows = list_derived_universe_views()
    if search:
        needle = search.strip().lower()
        rows = [row for row in rows if needle in str(row.get("name", "")).lower()]
    rows.sort(key=lambda row: (str(row["name"]).lower(), str(row["uid"])))
    return collection_response(
        items=rows[offset : offset + limit],
        total=len(rows),
        limit=limit,
        offset=offset,
    )


def create_derived(request: DerivedUniverseCreateRequest):
    return create_derived_universe(**request.model_dump())


def get_derived(value: str):
    return get_derived_universe_view(value)


def update_derived(value: str, request: DerivedUniverseUpdateRequest):
    return update_derived_universe(value, **request.model_dump(exclude_unset=True))


def remove_derived(value: str):
    return delete_derived_universe(value)


def materialize_derived(value: str, *, execute: bool):
    return run_derived_universe(value, execute=execute)


def derived_assets(value: str, *, limit: int, offset: int):
    rows = list_derived_universe_assets(value)
    return collection_response(
        items=rows[offset : offset + limit],
        total=len(rows),
        limit=limit,
        offset=offset,
    )


def derived_mappings(value: str, *, active_only: bool):
    rows = list_derived_universe_mappings(value, active_only=active_only)
    return [json_safe(row.model_dump(mode="json")) for row in rows]


__all__ = [
    "create_derived",
    "derived_assets",
    "derived_mappings",
    "get_derived",
    "list_derived",
    "materialize_derived",
    "remove_derived",
    "update_derived",
]
