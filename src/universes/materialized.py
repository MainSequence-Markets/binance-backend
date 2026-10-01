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


def get_asset_universe_view(universe_uid: uuid.UUID | str) -> dict[str, Any] | None:
    from msm.api.base import operation_result_rows
    from msm.bootstrap import resolve_runtime
    from msm.models import AssetCategoryMembershipTable, AssetCategoryTable
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import func, select

    from src.assets.msm_runtime import create_universe_markets_runtime
    from src.universes.sources import UniverseSourceTable

    create_universe_markets_runtime()
    runtime = resolve_runtime(
        models=[
            UniverseSourceTable,
            AssetCategoryTable,
            AssetCategoryMembershipTable,
            AssetUniverseTable,
        ],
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
            AssetCategoryTable.unique_identifier.label("category_unique_identifier"),
            AssetCategoryTable.display_name.label("display_name"),
            AssetCategoryTable.description.label("description"),
            func.count(AssetCategoryMembershipTable.asset_uid).label("asset_count"),
        )
        .select_from(AssetUniverseTable)
        .join(UniverseSourceTable, AssetUniverseTable.source_uid == UniverseSourceTable.uid)
        .join(AssetCategoryTable, AssetUniverseTable.asset_category_uid == AssetCategoryTable.uid)
        .outerjoin(
            AssetCategoryMembershipTable,
            AssetCategoryMembershipTable.category_uid == AssetCategoryTable.uid,
        )
        .where(AssetUniverseTable.uid == uuid.UUID(str(universe_uid)))
        .group_by(AssetUniverseTable.uid, UniverseSourceTable.uid, AssetCategoryTable.uid)
    )
    operation = compile_markets_statement(
        statement,
        context=runtime.context,
        operation="select",
        models=[
            UniverseSourceTable,
            AssetCategoryTable,
            AssetCategoryMembershipTable,
            AssetUniverseTable,
        ],
        access="read",
    )
    rows = operation_result_rows(execute_markets_operation(operation, context=runtime.context))
    if not rows:
        return None
    row = rows[0]
    return {
        **row,
        "uid": str(row["uid"]),
        "source_uid": str(row["source_uid"]),
        "asset_category_uid": str(row["asset_category_uid"]),
        "asset_count": int(row.get("asset_count", 0)),
        "top_n": (
            int(row.get("asset_count", 0))
            if row.get("source_kind") == "stablecoins"
            else int(row["top_n"])
        ),
        "asset_category": {
            "uid": str(row["asset_category_uid"]),
            "unique_identifier": row["category_unique_identifier"],
            "display_name": row["display_name"],
            "description": row.get("description"),
        },
    }


def list_asset_universes(
    *,
    limit: int = 25,
    offset: int = 0,
    search: str | None = None,
    locked: bool | None = None,
    ordering: str = "display_name",
) -> tuple[list[dict[str, Any]], int]:
    from msm.api.base import operation_result_rows
    from msm.bootstrap import resolve_runtime
    from msm.models import AssetCategoryMembershipTable, AssetCategoryTable
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import func, or_, select

    from src.assets.msm_runtime import create_universe_markets_runtime
    from src.universes.sources import UniverseSourceTable

    create_universe_markets_runtime()
    models = [
        UniverseSourceTable,
        AssetCategoryTable,
        AssetCategoryMembershipTable,
        AssetUniverseTable,
    ]
    runtime = resolve_runtime(models=models, row_model_name="AssetUniverse")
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
            AssetCategoryTable.unique_identifier.label("category_unique_identifier"),
            AssetCategoryTable.display_name.label("display_name"),
            AssetCategoryTable.description.label("description"),
            func.count(AssetCategoryMembershipTable.asset_uid).label("asset_count"),
        )
        .select_from(AssetUniverseTable)
        .join(UniverseSourceTable, AssetUniverseTable.source_uid == UniverseSourceTable.uid)
        .join(AssetCategoryTable, AssetUniverseTable.asset_category_uid == AssetCategoryTable.uid)
        .outerjoin(
            AssetCategoryMembershipTable,
            AssetCategoryMembershipTable.category_uid == AssetCategoryTable.uid,
        )
    )
    if locked is not None:
        statement = statement.where(AssetUniverseTable.is_locked == locked)
    if search:
        pattern = f"%{search.strip()}%"
        statement = statement.where(
            or_(
                UniverseSourceTable.name.ilike(pattern),
                UniverseSourceTable.provider.ilike(pattern),
                AssetCategoryTable.display_name.ilike(pattern),
            )
        )
    statement = statement.group_by(
        AssetUniverseTable.uid,
        UniverseSourceTable.uid,
        AssetCategoryTable.uid,
    )
    count_statement = select(func.count().label("count")).select_from(statement.subquery())
    descending = ordering.startswith("-")
    key = ordering.removeprefix("-")
    columns = {
        "display_name": AssetCategoryTable.display_name,
        "top_n": UniverseSourceTable.top_n,
        "updated_at": AssetUniverseTable.updated_at,
    }
    if key not in columns:
        raise ValueError(f"Unsupported universe ordering {ordering!r}.")
    order = columns[key].desc() if descending else columns[key].asc()
    page_operation = compile_markets_statement(
        statement.order_by(order, AssetUniverseTable.uid.asc()).limit(limit).offset(offset),
        context=runtime.context,
        operation="select",
        models=models,
        access="read",
    )
    count_operation = compile_markets_statement(
        count_statement,
        context=runtime.context,
        operation="select",
        models=models,
        access="read",
    )
    rows = operation_result_rows(execute_markets_operation(page_operation, context=runtime.context))
    count_rows = operation_result_rows(
        execute_markets_operation(count_operation, context=runtime.context)
    )
    items = [
        {
            **row,
            "uid": str(row["uid"]),
            "source_uid": str(row["source_uid"]),
            "asset_category_uid": str(row["asset_category_uid"]),
            "asset_count": int(row.get("asset_count", 0)),
            "top_n": (
                int(row.get("asset_count", 0))
                if row.get("source_kind") == "stablecoins"
                else int(row["top_n"])
            ),
        }
        for row in rows
    ]
    return items, int(count_rows[0].get("count", 0)) if count_rows else 0


def list_asset_universe_assets(universe_uid: uuid.UUID | str) -> list[dict[str, Any]]:
    from msm.api.base import operation_result_rows
    from msm.bootstrap import resolve_runtime
    from msm.models import AssetCategoryMembershipTable, AssetTable
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    from src.assets.msm_runtime import create_universe_markets_runtime

    universe, _, _ = require_asset_universe_links(universe_uid)
    create_universe_markets_runtime()
    models = [AssetCategoryMembershipTable, AssetTable]
    runtime = resolve_runtime(models=models, row_model_name="AssetCategoryMembership")
    statement = (
        select(
            AssetTable.uid.label("uid"),
            AssetTable.unique_identifier.label("unique_identifier"),
            AssetTable.asset_type.label("asset_type"),
        )
        .join(
            AssetCategoryMembershipTable,
            AssetCategoryMembershipTable.asset_uid == AssetTable.uid,
        )
        .where(AssetCategoryMembershipTable.category_uid == universe.asset_category_uid)
        .order_by(AssetTable.unique_identifier.asc())
    )
    operation = compile_markets_statement(
        statement,
        context=runtime.context,
        operation="select",
        models=models,
        access="read",
    )
    return [
        {**row, "uid": str(row["uid"])}
        for row in operation_result_rows(
            execute_markets_operation(operation, context=runtime.context)
        )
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
    from msm.repositories.asset_categories import (
        build_delete_asset_category_memberships_for_category_operation,
    )
    from msm.repositories.base import execute_markets_operation

    from src.assets.msm_runtime import create_universe_markets_runtime

    current = get_asset_universe_view(universe_uid)
    if current is None:
        raise LookupError(f"Asset Universe {universe_uid!s} does not exist.")
    if current["source_kind"] == "stablecoins":
        raise ValueError(
            "The required Stablecoins Universe cannot be removed; edit its membership instead."
        )
    runtime = create_universe_markets_runtime()
    operation = build_delete_asset_category_memberships_for_category_operation(
        runtime.context,
        category_uid=current["asset_category_uid"],
    )
    execute_markets_operation(operation, context=runtime.context)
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
