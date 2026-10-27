"""Persisted Derived Universe identity and currency-to-instrument mappings."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from typing import Any, ClassVar, Literal

from msm.api.base import MarketsMetaTableRow, operation_result_rows
from msm.base import MarketsBase, markets_table_args, new_markets_uid
from msm.models.assets import AssetTable
from msm.models.assets.categories import AssetCategoryTable
from pydantic import ConfigDict
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from src.metatable_mixins import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin
from src.universes.registry import AssetUniverseTable
from src.universes.sources import utc_now

DerivedUniverseTargetType = Literal["base_currency", "usdm_perpetual"]


class DerivedUniverseTable(ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, MarketsBase):
    """One reusable instrument projection of a market-cap Asset Universe."""

    __project_storage_concept__ = "derived_universe"
    __markets_base_identifier__ = "DerivedUniverse"
    __metatable_description__ = (
        "Reusable derived Universes that resolve a market-cap currency ranking into one "
        "materialized base-currency or Binance USD-M perpetual AssetCategory."
    )
    __table_args__ = markets_table_args(
        "DerivedUniverse",
        CheckConstraint(
            "target_type in ('base_currency', 'usdm_perpetual')",
            name="supported_target_type",
        ),
        CheckConstraint(
            "target_type != 'usdm_perpetual' or valuation_quote_asset_uid is not null",
            name="future_quote_required",
        ),
        CheckConstraint(
            "target_type != 'base_currency' or valuation_quote_asset_uid is null",
            name="base_currency_quote_forbidden",
        ),
        Index(None, "source_universe_uid"),
        Index(None, "asset_category_uid", unique=True),
        Index(None, "target_type"),
        Index(None, "is_locked"),
        Index(
            None,
            "source_universe_uid",
            "target_type",
            "valuation_quote_asset_uid",
            unique=True,
        ),
    )

    uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_markets_uid,
        info={"label": "Derived Universe UID", "description": "Stable bridge identity."},
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={"label": "Name", "description": "Human-readable Derived Universe name."},
    )
    source_universe_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{AssetUniverseTable.__table__.fullname}.uid", ondelete="RESTRICT"),
        nullable=False,
        info={
            "label": "Source Universe",
            "description": "Market-cap Asset Universe whose ranking policy is projected.",
        },
    )
    target_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={
            "label": "Target Type",
            "description": "Base-currency identity or validated Binance USD-M perpetual exposure.",
        },
    )
    valuation_quote_asset_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{AssetTable.__table__.fullname}.uid", ondelete="RESTRICT"),
        nullable=True,
        info={
            "label": "Valuation Quote Asset",
            "description": "Required quote, margin, and settlement currency for Futures.",
        },
    )
    asset_category_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{AssetCategoryTable.__table__.fullname}.uid", ondelete="RESTRICT"),
        nullable=False,
        info={
            "label": "Target Asset Category",
            "description": "Owned category containing current derived membership.",
        },
    )
    is_locked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        info={"label": "Locked", "description": "Whether rematerialization is blocked."},
    )
    last_materialized_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={
            "label": "Last Materialized At",
            "description": "Market-cap observation time represented by current membership.",
        },
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        info={"label": "Created At", "description": "UTC creation timestamp."},
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        info={"label": "Updated At", "description": "UTC latest-change timestamp."},
    )


class DerivedUniverseMappingTable(
    ProjectStorageNameMixin,
    BinanceMarketsMetaTableMixin,
    MarketsBase,
):
    """One historically retained source-currency to target-Asset mapping."""

    __project_storage_concept__ = "derived_universe_mapping"
    __markets_base_identifier__ = "DerivedUniverseMapping"
    __metatable_description__ = (
        "Current and historical source-currency to target-Asset mappings owned by a "
        "DerivedUniverse. Active rows define current membership."
    )
    __table_args__ = markets_table_args(
        "DerivedUniverseMapping",
        CheckConstraint("provider_rank > 0", name="positive_provider_rank"),
        Index(None, "derived_universe_uid"),
        Index(None, "derived_universe_uid", "is_active"),
        Index(None, "derived_universe_uid", "source_asset_identifier", unique=True),
        Index(None, "derived_universe_uid", "target_asset_identifier", unique=True),
    )

    uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_markets_uid,
        info={"label": "Mapping UID", "description": "Stable mapping-row identity."},
    )
    derived_universe_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{DerivedUniverseTable.__table__.fullname}.uid", ondelete="CASCADE"),
        nullable=False,
        info={
            "label": "Derived Universe UID",
            "description": "Derived Universe that owns this mapping.",
        },
    )
    source_asset_identifier: Mapped[str] = mapped_column(
        String(255),
        ForeignKey(f"{AssetTable.__table__.fullname}.unique_identifier", ondelete="RESTRICT"),
        nullable=False,
        info={"label": "Source Currency", "description": "Ranked base-currency Asset."},
    )
    target_asset_identifier: Mapped[str] = mapped_column(
        String(255),
        ForeignKey(f"{AssetTable.__table__.fullname}.unique_identifier", ondelete="RESTRICT"),
        nullable=False,
        info={"label": "Target Asset", "description": "Materialized tradable Asset."},
    )
    provider_rank: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        info={"label": "Provider Rank", "description": "Source market-cap rank."},
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        info={"label": "Active", "description": "Whether the mapping is current."},
    )
    binance_symbol: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={"label": "Binance Symbol", "description": "Provider target symbol."},
    )
    contract_size: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        info={"label": "Contract Size", "description": "Persisted Future contract size."},
    )
    quantity_step: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        info={"label": "Quantity Step", "description": "Persisted order quantity step."},
    )
    contract_unit: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        info={"label": "Contract Unit", "description": "Future contract base unit."},
    )
    settlement_asset_identifier: Mapped[str | None] = mapped_column(
        String(255),
        ForeignKey(f"{AssetTable.__table__.fullname}.unique_identifier", ondelete="RESTRICT"),
        nullable=True,
        info={
            "label": "Settlement Asset",
            "description": "Persisted Future settlement Asset identifier.",
        },
    )
    execution_terms_revision: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={
            "label": "Execution Terms Revision",
            "description": "Stable revision of validated target execution terms.",
        },
    )
    selected_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={
            "label": "Selected At",
            "description": "UTC time of the market-cap selection batch.",
        },
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        info={"label": "Created At", "description": "UTC creation timestamp."},
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        info={"label": "Updated At", "description": "UTC latest-change timestamp."},
    )


class DerivedUniverse(MarketsMetaTableRow):
    model_config = ConfigDict(extra="ignore", frozen=True)
    __table__: ClassVar[type[DerivedUniverseTable]] = DerivedUniverseTable
    # Own tables only: the AssetCategory and quote Asset it references are Markets registries.
    __required_tables__: ClassVar[list[type[Any]]] = [
        AssetUniverseTable,
        DerivedUniverseTable,
    ]

    name: str
    source_universe_uid: uuid.UUID
    target_type: DerivedUniverseTargetType
    valuation_quote_asset_uid: uuid.UUID | None
    asset_category_uid: uuid.UUID
    is_locked: bool
    last_materialized_at: dt.datetime | None
    created_at: dt.datetime
    updated_at: dt.datetime


class DerivedUniverseMapping(MarketsMetaTableRow):
    model_config = ConfigDict(extra="ignore", frozen=True)
    __table__: ClassVar[type[DerivedUniverseMappingTable]] = DerivedUniverseMappingTable
    __required_tables__: ClassVar[list[type[Any]]] = [
        DerivedUniverseTable,
        DerivedUniverseMappingTable,
    ]

    derived_universe_uid: uuid.UUID
    source_asset_identifier: str
    target_asset_identifier: str
    provider_rank: int
    is_active: bool
    binance_symbol: str | None
    contract_size: float | None
    quantity_step: float | None
    contract_unit: str | None
    settlement_asset_identifier: str | None
    execution_terms_revision: str | None
    selected_at: dt.datetime
    created_at: dt.datetime
    updated_at: dt.datetime


def _start_runtime() -> Any:
    from src.assets.msm_runtime import create_universe_markets_runtime

    return create_universe_markets_runtime(
        models=[DerivedUniverseTable, DerivedUniverseMappingTable]
    )


def _create_row(model: type, values: dict[str, Any], row_type: type):
    from msm.bootstrap import resolve_runtime
    from msm.repositories.crud import create_model

    _start_runtime()
    runtime = resolve_runtime(models=[model], row_model_name=row_type.__name__)
    result = create_model(runtime.context, model=model, values=values)
    rows = operation_result_rows(result)
    if not rows:
        raise RuntimeError(f"{row_type.__name__} create returned no row.")
    return row_type.model_validate(rows[0])


def create_derived_universe_row(
    *,
    name: str,
    source_universe_uid: uuid.UUID | str,
    target_type: DerivedUniverseTargetType,
    asset_category_uid: uuid.UUID | str,
    valuation_quote_asset_uid: uuid.UUID | str | None = None,
    uid: uuid.UUID | str | None = None,
) -> DerivedUniverse:
    if target_type not in ("base_currency", "usdm_perpetual"):
        raise ValueError("target_type must be base_currency or usdm_perpetual.")
    if target_type == "usdm_perpetual" and valuation_quote_asset_uid is None:
        raise ValueError("USD-M perpetual Derived Universes require a valuation quote Asset.")
    if target_type == "base_currency" and valuation_quote_asset_uid is not None:
        raise ValueError("Base-currency Derived Universes do not accept a quote Asset.")
    source_uid = uuid.UUID(str(source_universe_uid))
    quote_uid = (
        None
        if valuation_quote_asset_uid is None
        else uuid.UUID(str(valuation_quote_asset_uid))
    )
    duplicates = [
        row
        for row in list_derived_universes()
        if row.source_universe_uid == source_uid
        and row.target_type == target_type
        and row.valuation_quote_asset_uid == quote_uid
    ]
    if duplicates:
        raise ValueError("An equivalent Derived Universe already exists.")
    now = utc_now()
    return _create_row(
        DerivedUniverseTable,
        {
            "uid": uuid.UUID(str(uid)) if uid is not None else new_markets_uid(),
            "name": str(name).strip(),
            "source_universe_uid": source_uid,
            "target_type": target_type,
            "valuation_quote_asset_uid": quote_uid,
            "asset_category_uid": uuid.UUID(str(asset_category_uid)),
            "is_locked": False,
            "last_materialized_at": None,
            "created_at": now,
            "updated_at": now,
        },
        DerivedUniverse,
    )


def get_derived_universe(derived_universe_uid: uuid.UUID | str) -> DerivedUniverse | None:
    _start_runtime()
    return DerivedUniverse.get_by_uid(derived_universe_uid)


def list_derived_universes() -> list[DerivedUniverse]:
    _start_runtime()
    return sorted(DerivedUniverse.filter(limit=2000), key=lambda row: (row.name, str(row.uid)))


def list_derived_universe_mappings(
    derived_universe_uid: uuid.UUID | str,
    *,
    active_only: bool = False,
) -> list[DerivedUniverseMapping]:
    _start_runtime()
    filters: dict[str, Any] = {"derived_universe_uid": str(derived_universe_uid)}
    if active_only:
        filters["is_active"] = True
    rows = DerivedUniverseMapping.filter(**filters, limit=4000)
    return sorted(rows, key=lambda row: (row.provider_rank, row.source_asset_identifier))


def replace_active_derived_universe_mappings(
    derived_universe_uid: uuid.UUID | str,
    mappings: Sequence[dict[str, Any]],
    *,
    selected_at: dt.datetime,
) -> tuple[DerivedUniverseMapping, ...]:
    """Replace the active mapping view while retaining former rows for replay."""

    universe_uid = uuid.UUID(str(derived_universe_uid))
    existing = list_derived_universe_mappings(universe_uid)
    by_source = {row.source_asset_identifier: row for row in existing}
    normalized_mappings = [dict(mapping) for mapping in mappings]
    source_identifiers = [
        str(mapping["source_asset_identifier"]) for mapping in normalized_mappings
    ]
    target_identifiers = [
        str(mapping["target_asset_identifier"]) for mapping in normalized_mappings
    ]
    if len(set(source_identifiers)) != len(source_identifiers):
        raise ValueError("Derived Universe mappings contain duplicate source currencies.")
    if len(set(target_identifiers)) != len(target_identifiers):
        raise ValueError("Derived Universe mappings contain duplicate target Assets.")
    remapped = sorted(
        source_identifier
        for source_identifier, target_identifier in zip(
            source_identifiers,
            target_identifiers,
            strict=True,
        )
        if (current := by_source.get(source_identifier)) is not None
        and current.target_asset_identifier != target_identifier
    )
    if remapped:
        raise ValueError(
            "A Derived Universe source currency cannot be remapped to a different "
            "target Asset; create a new Derived Universe. Affected sources: "
            + ", ".join(remapped)
        )
    now = utc_now()
    for row in existing:
        if row.is_active:
            DerivedUniverseMapping.update(row.uid, {"is_active": False, "updated_at": now})

    active: list[DerivedUniverseMapping] = []
    for mapping in normalized_mappings:
        source_identifier = str(mapping["source_asset_identifier"])
        values = {
            "derived_universe_uid": universe_uid,
            "source_asset_identifier": source_identifier,
            "target_asset_identifier": str(mapping["target_asset_identifier"]),
            "provider_rank": int(mapping["provider_rank"]),
            "binance_symbol": mapping.get("binance_symbol"),
            "contract_size": mapping.get("contract_size"),
            "quantity_step": mapping.get("quantity_step"),
            "contract_unit": mapping.get("contract_unit"),
            "settlement_asset_identifier": mapping.get(
                "settlement_asset_identifier"
            ),
            "execution_terms_revision": mapping.get("execution_terms_revision"),
            "selected_at": selected_at,
            "is_active": True,
            "updated_at": now,
        }
        current = by_source.get(source_identifier)
        if current is None:
            values.update({"uid": new_markets_uid(), "created_at": now})
            active.append(
                _create_row(
                    DerivedUniverseMappingTable,
                    values,
                    DerivedUniverseMapping,
                )
            )
        else:
            active.append(DerivedUniverseMapping.update(current.uid, values))

    DerivedUniverse.update(
        universe_uid,
        {"last_materialized_at": selected_at, "updated_at": now},
    )
    return tuple(sorted(active, key=lambda row: (row.provider_rank, row.source_asset_identifier)))


def exposure_mapping_from_row(row: DerivedUniverseMapping):
    """Convert one persisted Futures bridge row into the accounting value object."""

    from src.portfolios.exposure import BinancePortfolioExposureMapping

    required = {
        "binance_symbol": row.binance_symbol,
        "contract_size": row.contract_size,
        "quantity_step": row.quantity_step,
        "contract_unit": row.contract_unit,
        "settlement_asset_identifier": row.settlement_asset_identifier,
        "execution_terms_revision": row.execution_terms_revision,
    }
    missing = sorted(key for key, value in required.items() if value is None or value == "")
    if missing:
        raise ValueError(
            f"Derived Universe mapping {row.uid!s} lacks Futures execution fields: "
            + ", ".join(missing)
        )
    return BinancePortfolioExposureMapping(
        source_currency_identifier=row.source_asset_identifier,
        held_asset_identifier=row.target_asset_identifier,
        binance_symbol=str(row.binance_symbol),
        contract_size=float(row.contract_size),
        quantity_step=float(row.quantity_step),
        contract_unit=str(row.contract_unit),
        settlement_asset_identifier=str(row.settlement_asset_identifier),
        execution_terms_revision=str(row.execution_terms_revision),
    )


def set_derived_universe_locked(
    derived_universe_uid: uuid.UUID | str,
    *,
    is_locked: bool,
) -> DerivedUniverse:
    if get_derived_universe(derived_universe_uid) is None:
        raise LookupError(f"Derived Universe {derived_universe_uid!s} does not exist.")
    return DerivedUniverse.update(
        derived_universe_uid,
        {"is_locked": bool(is_locked), "updated_at": utc_now()},
    )


__all__ = [
    "DerivedUniverse",
    "DerivedUniverseMapping",
    "DerivedUniverseMappingTable",
    "DerivedUniverseTable",
    "DerivedUniverseTargetType",
    "create_derived_universe_row",
    "exposure_mapping_from_row",
    "get_derived_universe",
    "list_derived_universe_mappings",
    "list_derived_universes",
    "replace_active_derived_universe_mappings",
    "set_derived_universe_locked",
]
