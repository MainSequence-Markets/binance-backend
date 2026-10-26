"""Lifecycle and views for connector-owned Asset Universes."""

from __future__ import annotations

import uuid
from typing import Any

from src.universes.registry import (
    AssetUniverse,
    AssetUniverseTable,
    create_asset_universe_row,
    get_asset_universe,
    get_asset_universe_by_source_uid,
    set_asset_universe_locked,
)

INTERNAL_UNIVERSE_PREFIX = "BINANCE__UNIVERSE__"
STABLECOIN_UNIVERSE_NAME = "Stablecoins"


def category_identifier_for_universe(universe_uid: uuid.UUID | str) -> str:
    return f"{INTERNAL_UNIVERSE_PREFIX}{str(universe_uid).upper()}"


def require_asset_universe_links(universe_uid: uuid.UUID | str) -> tuple[Any, Any, Any]:
    from msm.api.assets import AssetCategory

    from src.universes.sources import get_universe_source

    universe = get_asset_universe(universe_uid)
    if universe is None:
        raise LookupError(f"Asset Universe {universe_uid!s} does not exist.")
    source = get_universe_source(universe.source_uid)
    if source is None:
        raise RuntimeError(
            f"Asset Universe {universe_uid!s} references missing source {universe.source_uid!s}."
        )
    category = AssetCategory.get_by_uid(universe.asset_category_uid)
    if category is None:
        raise RuntimeError(
            f"Asset Universe {universe_uid!s} references missing AssetCategory "
            f"{universe.asset_category_uid!s}."
        )
    return universe, source, category


def _universe_source_rows(
    *,
    universe_uid: uuid.UUID | str | None = None,
    locked: bool | None = None,
) -> list[dict[str, Any]]:
    """Own rows: each Asset Universe joined to its source, from this connector's tables only."""

    from msm.api.base import operation_result_rows
    from msm.bootstrap import resolve_runtime
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    from src.assets.msm_runtime import create_universe_markets_runtime
    from src.universes.sources import UniverseSourceTable

    create_universe_markets_runtime()
    runtime = resolve_runtime(
        models=[UniverseSourceTable, AssetUniverseTable],
        row_model_name="AssetUniverse",
    )
    statement = (
        select(
            AssetUniverseTable.uid.label("uid"),
            AssetUniverseTable.source_uid.label("source_uid"),
            AssetUniverseTable.asset_category_uid.label("asset_category_uid"),
            AssetUniverseTable.is_locked.label("is_locked"),
            AssetUniverseTable.created_at.label("created_at"),
            AssetUniverseTable.updated_at.label("updated_at"),
            UniverseSourceTable.name.label("name"),
            UniverseSourceTable.source_kind.label("source_kind"),
            UniverseSourceTable.provider.label("provider"),
            UniverseSourceTable.top_n.label("top_n"),
            UniverseSourceTable.denomination.label("denomination"),
            UniverseSourceTable.exclude_stablecoins.label("exclude_stablecoins"),
            UniverseSourceTable.excluded_currency_symbols.label("excluded_currency_symbols"),
        )
        .select_from(AssetUniverseTable)
        .join(UniverseSourceTable, AssetUniverseTable.source_uid == UniverseSourceTable.uid)
    )
    if universe_uid is not None:
        statement = statement.where(AssetUniverseTable.uid == uuid.UUID(str(universe_uid)))
    if locked is not None:
        statement = statement.where(AssetUniverseTable.is_locked == locked)
    operation = compile_markets_statement(
        statement,
        context=runtime.context,
        operation="select",
    )
    return operation_result_rows(execute_markets_operation(operation, context=runtime.context))


def _categories_by_uid(category_uids: list[str]) -> dict[str, Any]:
    """The universes' AssetCategory rows, in one Markets API row call."""

    from msm.api.assets import AssetCategory

    uids = sorted(set(category_uids))
    if not uids:
        return {}
    return {
        str(category.uid): category
        for category in AssetCategory.filter(uid__in=uids, limit=len(uids))
    }


def _membership_counts(category_uids: list[str]) -> dict[str, int]:
    """Member count per AssetCategory, from one paged Markets API membership read."""

    from msm.api.assets import AssetCategoryMembership

    from src.markets_api import filter_rows

    uids = sorted(set(category_uids))
    if not uids:
        return {}
    counts = dict.fromkeys(uids, 0)
    for membership in filter_rows(AssetCategoryMembership, category_uid__in=uids):
        key = str(membership.category_uid)
        counts[key] = counts.get(key, 0) + 1
    return counts


def _universe_row(
    row: dict[str, Any], category: Any, *, asset_count: int
) -> dict[str, Any]:
    """The universe view shape the API serves: own columns plus the category's name."""

    return {
        **row,
        "uid": str(row["uid"]),
        "source_uid": str(row["source_uid"]),
        "asset_category_uid": str(row["asset_category_uid"]),
        "category_unique_identifier": category.unique_identifier,
        "display_name": category.display_name,
        "description": category.description,
        "asset_count": int(asset_count),
        "top_n": (
            int(asset_count) if row.get("source_kind") == "stablecoins" else int(row["top_n"])
        ),
    }


def get_asset_universe_view(universe_uid: uuid.UUID | str) -> dict[str, Any] | None:
    rows = _universe_source_rows(universe_uid=universe_uid)
    if not rows:
        return None
    row = rows[0]
    category_uid = str(row["asset_category_uid"])
    category = _categories_by_uid([category_uid]).get(category_uid)
    if category is None:
        return None
    view = _universe_row(row, category, asset_count=_membership_counts([category_uid])[category_uid])
    view["asset_category"] = {
        "uid": category_uid,
        "unique_identifier": category.unique_identifier,
        "display_name": category.display_name,
        "description": category.description,
    }
    return view


def list_asset_universes(
    *,
    limit: int = 25,
    offset: int = 0,
    search: str | None = None,
    locked: bool | None = None,
    ordering: str = "display_name",
) -> tuple[list[dict[str, Any]], int]:
    """One page of Asset Universes.

    The own rows are read with one statement; their categories (display name, description) and
    member counts come from the Markets API in one call each. Universes are few, so search and
    ordering on the category's display name run in memory.
    """

    descending = ordering.startswith("-")
    key = ordering.removeprefix("-")
    if key not in {"display_name", "top_n", "updated_at"}:
        raise ValueError(f"Unsupported universe ordering {ordering!r}.")

    rows = _universe_source_rows(locked=locked)
    categories = _categories_by_uid([str(row["asset_category_uid"]) for row in rows])
    joined = [
        (row, categories[str(row["asset_category_uid"])])
        for row in rows
        if str(row["asset_category_uid"]) in categories
    ]
    if search:
        needle = search.strip().casefold()
        joined = [
            (row, category)
            for row, category in joined
            if needle in str(row.get("name") or "").casefold()
            or needle in str(row.get("provider") or "").casefold()
            or needle in str(category.display_name or "").casefold()
        ]

    def sort_value(item: tuple[dict[str, Any], Any]) -> Any:
        row, category = item
        if key == "display_name":
            return str(category.display_name)
        return row[key]

    joined.sort(key=lambda item: str(item[0]["uid"]))
    joined.sort(key=sort_value, reverse=descending)
    page = joined[offset : offset + limit]
    counts = _membership_counts([str(row["asset_category_uid"]) for row, _ in page])
    items = [
        _universe_row(row, category, asset_count=counts.get(str(row["asset_category_uid"]), 0))
        for row, category in page
    ]
    return items, len(joined)


def list_asset_universe_assets(universe_uid: uuid.UUID | str) -> list[dict[str, Any]]:
    """The universe's member Assets, ordered by identifier: two Markets API row calls."""

    from src.assets.msm_runtime import create_universe_markets_runtime
    from src.markets_api import assets_by_uid, category_member_asset_uids

    universe, _, _ = require_asset_universe_links(universe_uid)
    create_universe_markets_runtime()
    assets = assets_by_uid(category_member_asset_uids(universe.asset_category_uid))
    return [
        {
            "uid": str(asset.uid),
            "unique_identifier": asset.unique_identifier,
            "asset_type": asset.asset_type,
        }
        for asset in sorted(assets.values(), key=lambda asset: str(asset.unique_identifier))
    ]


def create_asset_universe_configuration(
    *, source_uid: uuid.UUID | str, display_name: str | None = None
) -> dict[str, Any]:
    from msm.api.assets import AssetCategory
    from msm.base import new_markets_uid

    from mainsequence.client.exceptions import ConflictError
    from src.assets.msm_runtime import create_universe_markets_runtime
    from src.universes.sources import get_universe_source

    source = get_universe_source(source_uid)
    if source is None:
        raise LookupError(f"Universe source {source_uid!s} does not exist.")
    if source.source_kind != "stablecoins":
        ensure_stablecoin_asset_universe()
    if get_asset_universe_by_source_uid(source_uid) is not None:
        raise ValueError(f"Universe source {source_uid!s} already has a registered Asset Universe.")
    universe_uid = new_markets_uid()
    create_universe_markets_runtime()
    normalized_display_name = (display_name or source.name).strip()
    if not normalized_display_name:
        raise ValueError("Asset Universe display_name must not be empty.")
    category = None
    universe: AssetUniverse | None = None
    try:
        category = AssetCategory.create(
            unique_identifier=category_identifier_for_universe(universe_uid),
            display_name=normalized_display_name,
            description=(
                "User-maintained stablecoin quote assets for Futures and portfolio valuation."
                if source.source_kind == "stablecoins"
                else f"Materialized base-currency universe for source {source.uid!s}."
            ),
            metadata_json=None,
        )
        universe = create_asset_universe_row(
            uid=universe_uid,
            source_uid=source.uid,
            asset_category_uid=category.uid,
            is_locked=False,
        )
        created = get_asset_universe_view(universe.uid)
        if created is None:
            raise RuntimeError("Created Asset Universe could not be read back.")
        return created
    except ConflictError:
        if universe is not None:
            AssetUniverse.delete(universe.uid)
        if category is not None:
            AssetCategory.delete(category.uid)
        existing = get_asset_universe_by_source_uid(source.uid)
        if existing is None:
            raise
        created = get_asset_universe_view(existing.uid)
        if created is None:
            raise RuntimeError("Concurrently created Asset Universe could not be read back.")
        return created
    except Exception:
        if universe is not None:
            AssetUniverse.delete(universe.uid)
        if category is not None:
            AssetCategory.delete(category.uid)
        raise


def replace_stablecoin_universe_symbols(
    universe_uid: uuid.UUID | str,
    *,
    currency_symbols: list[str] | tuple[str, ...],
) -> dict[str, Any]:
    """Register and atomically replace the user-maintained stablecoin membership."""

    from msm.api.assets import AssetCategory

    from src.universes.services import register_currency_assets
    from src.universes.sources import (
        SOURCE_KIND_STABLECOINS,
        normalize_currency_symbols,
    )

    universe, source, _category = require_asset_universe_links(universe_uid)
    if source.source_kind != SOURCE_KIND_STABLECOINS:
        raise ValueError("currency_symbols can only update the Stablecoins Universe.")
    if universe.is_locked:
        raise ValueError(f"Asset Universe {universe_uid!s} is locked.")
    normalized_symbols = normalize_currency_symbols(currency_symbols)
    if not normalized_symbols:
        raise ValueError("The Stablecoins Universe must contain at least one symbol.")
    assets_by_symbol = register_currency_assets(normalized_symbols)
    memberships = AssetCategory.replace_memberships(
        category_uid=universe.asset_category_uid,
        asset_uids=[assets_by_symbol[symbol].uid for symbol in normalized_symbols],
    )
    updated = get_asset_universe_view(universe.uid)
    if updated is None:
        raise RuntimeError("Updated Stablecoins Universe could not be read back.")
    if len(memberships) != len(normalized_symbols):
        raise RuntimeError("Stablecoins Universe membership replacement was incomplete.")
    return updated


def get_stablecoin_asset_universe() -> AssetUniverse | None:
    """Return the registered Stablecoins Universe without mutating platform state."""

    from src.universes.sources import get_stablecoin_universe_source

    source = get_stablecoin_universe_source()
    if source is None:
        return None
    return get_asset_universe_by_source_uid(source.uid)


def ensure_stablecoin_asset_universe() -> dict[str, Any]:
    """Ensure the one user-visible Stablecoins Universe and its registered Assets exist."""

    from src.stablecoins import STABLE_COINS_SYMBOLS
    from src.universes.sources import (
        PROVIDER_MANUAL,
        SOURCE_KIND_STABLECOINS,
        create_universe_source,
        get_stablecoin_universe_source,
        update_universe_source,
    )

    source = get_stablecoin_universe_source()
    if source is None:
        source = create_universe_source(
            name=STABLECOIN_UNIVERSE_NAME,
            source_kind=SOURCE_KIND_STABLECOINS,
            provider=PROVIDER_MANUAL,
            top_n=1,
            denomination="USD",
            exclude_stablecoins=False,
            excluded_currency_symbols=[],
            enabled=True,
        )
    if not source.enabled:
        source = update_universe_source(source.uid, enabled=True)

    universe = get_asset_universe_by_source_uid(source.uid)
    if universe is None:
        created = create_asset_universe_configuration(
            source_uid=source.uid,
            display_name=STABLECOIN_UNIVERSE_NAME,
        )
    else:
        created = get_asset_universe_view(universe.uid)
        if created is None:
            raise RuntimeError("Stablecoins Universe could not be read back.")

    if int(created["asset_count"]) == 0:
        created = replace_stablecoin_universe_symbols(
            created["uid"],
            currency_symbols=sorted(STABLE_COINS_SYMBOLS),
        )
    return created


def create_market_cap_asset_universe(
    *,
    name: str,
    top_n: int,
    source_kind: str = "market_cap",
    provider: str = "coinlore",
    denomination: str = "USD",
    exclude_stablecoins: bool = True,
    excluded_currency_symbols: list[str] | None = None,
) -> dict[str, Any]:
    """Create one user-facing Universe while keeping its source record internal."""
    from msm.base import new_markets_uid

    from src.universes.sources import (
        create_universe_source,
        delete_universe_source,
        update_universe_source,
    )

    candidate_source_uid = new_markets_uid()
    source = create_universe_source(
        uid=candidate_source_uid,
        name=name,
        source_kind=source_kind,
        provider=provider,
        top_n=top_n,
        denomination=denomination,
        exclude_stablecoins=exclude_stablecoins,
        excluded_currency_symbols=excluded_currency_symbols,
        enabled=True,
    )
    created_source = source.uid == candidate_source_uid
    was_enabled = source.enabled
    if get_asset_universe_by_source_uid(source.uid) is not None:
        raise ValueError("A Universe with the same market-cap configuration already exists.")
    if not was_enabled:
        source = update_universe_source(source.uid, enabled=True)

    try:
        return create_asset_universe_configuration(
            source_uid=source.uid,
            display_name=name,
        )
    except Exception:
        if created_source:
            delete_universe_source(source.uid)
        elif not was_enabled:
            update_universe_source(source.uid, enabled=False)
        raise


def update_asset_universe(
    universe_uid: uuid.UUID | str,
    *,
    display_name: str | None = None,
    description: str | None = None,
    is_locked: bool | None = None,
    currency_symbols: list[str] | None = None,
) -> dict[str, Any]:
    from msm.api.assets import AssetCategory

    current = get_asset_universe_view(universe_uid)
    if current is None:
        raise LookupError(f"Asset Universe {universe_uid!s} does not exist.")
    if currency_symbols is not None:
        current = replace_stablecoin_universe_symbols(
            universe_uid,
            currency_symbols=currency_symbols,
        )
    category_values = {
        key: value
        for key, value in {"display_name": display_name, "description": description}.items()
        if value is not None
    }
    if category_values:
        AssetCategory.update(current["asset_category_uid"], category_values)
    if is_locked is not None:
        set_asset_universe_locked(universe_uid, is_locked=is_locked)
    updated = get_asset_universe_view(universe_uid)
    if updated is None:
        raise RuntimeError("Updated Asset Universe could not be read back.")
    return updated


def delete_asset_universe(universe_uid: uuid.UUID | str) -> dict[str, Any]:
    from msm.api.assets import AssetCategory

    current = get_asset_universe_view(universe_uid)
    if current is None:
        raise LookupError(f"Asset Universe {universe_uid!s} does not exist.")
    if current["source_kind"] == "stablecoins":
        raise ValueError(
            "The required Stablecoins Universe cannot be removed; edit its membership instead."
        )
    # Replacing the membership with an empty set removes every member through the Markets API.
    AssetCategory.replace_memberships(category_uid=current["asset_category_uid"], asset_uids=[])
    AssetUniverse.delete(universe_uid)
    AssetCategory.delete(current["asset_category_uid"])
    return {
        "universe_uid": str(universe_uid),
        "source_uid": current["source_uid"],
        "asset_category_uid": current["asset_category_uid"],
        "deleted": True,
        "deleted_memberships": current["asset_count"],
    }


__all__ = [
    "INTERNAL_UNIVERSE_PREFIX",
    "STABLECOIN_UNIVERSE_NAME",
    "category_identifier_for_universe",
    "create_asset_universe_configuration",
    "create_market_cap_asset_universe",
    "ensure_stablecoin_asset_universe",
    "delete_asset_universe",
    "get_asset_universe_view",
    "get_stablecoin_asset_universe",
    "list_asset_universe_assets",
    "list_asset_universes",
    "replace_stablecoin_universe_symbols",
    "require_asset_universe_links",
    "update_asset_universe",
]
