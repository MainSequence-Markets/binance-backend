"""Connector-owned AssetUniverse identity and relational links."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, ClassVar

from msm.api.base import MarketsMetaTableRow, operation_result_rows
from msm.base import MarketsBase, markets_table_args, new_markets_uid
from msm.models.assets.categories import AssetCategoryTable
from pydantic import ConfigDict
from sqlalchemy import Boolean, DateTime, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from src.metatable_mixins import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin
from src.universes.sources import UniverseSourceTable, utc_now


class AssetUniverseTable(ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, MarketsBase):
    """One registered Universe linking a source to its owned category."""

    __project_storage_concept__ = "asset_universe"
    __markets_base_identifier__ = "AssetUniverse"
    __metatable_description__ = (
        "Connector-owned Asset Universes linking one explicit source configuration to one "
        "ms-markets AssetCategory materialization target."
    )
    __table_args__ = markets_table_args(
        "AssetUniverse",
        Index(None, "source_uid", unique=True),
        Index(None, "asset_category_uid", unique=True),
        Index(None, "is_locked"),
    )

    uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_markets_uid,
        info={"label": "Universe UID", "description": "Stable UUID identity of this Universe."},
    )
    source_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{UniverseSourceTable.__table__.fullname}.uid", ondelete="RESTRICT"),
        nullable=False,
        info={"label": "Source UID", "description": "The linked UniverseSource UID."},
    )
    asset_category_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{AssetCategoryTable.__table__.fullname}.uid", ondelete="RESTRICT"),
        nullable=False,
        info={
            "label": "Asset Category UID",
            "description": "The owned AssetCategory used to materialize selected currencies.",
        },
    )
    is_locked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        info={
            "label": "Locked",
            "description": (
                "Whether this Universe is blocked from planning, materialization, and new "
                "market-cap signal calculation."
            ),
        },
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        info={"label": "Created At", "description": "UTC time when the Universe was created."},
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        info={"label": "Updated At", "description": "UTC time of the latest lifecycle change."},
    )


class AssetUniverse(MarketsMetaTableRow):
    model_config = ConfigDict(extra="ignore", frozen=True)

    __table__: ClassVar[type[AssetUniverseTable]] = AssetUniverseTable
    # Own tables only: the AssetCategory it references is a Markets registry (ADR 0047).
    __required_tables__: ClassVar[list[type[Any]]] = [
        UniverseSourceTable,
        AssetUniverseTable,
    ]

    source_uid: uuid.UUID
    asset_category_uid: uuid.UUID
    is_locked: bool
    created_at: dt.datetime
    updated_at: dt.datetime


def _start_runtime() -> Any:
    from src.assets.msm_runtime import create_universe_markets_runtime

    return create_universe_markets_runtime()


def create_asset_universe_row(
    *,
    source_uid: uuid.UUID | str,
    asset_category_uid: uuid.UUID | str,
    is_locked: bool = False,
    uid: uuid.UUID | str | None = None,
) -> AssetUniverse:
    from msm.bootstrap import resolve_runtime
    from msm.repositories.crud import create_model

    now = utc_now()
    values = {
        "uid": uuid.UUID(str(uid)) if uid is not None else new_markets_uid(),
        "source_uid": uuid.UUID(str(source_uid)),
        "asset_category_uid": uuid.UUID(str(asset_category_uid)),
        "is_locked": bool(is_locked),
        "created_at": now,
        "updated_at": now,
    }
    _start_runtime()
    runtime = resolve_runtime(
        models=[UniverseSourceTable, AssetUniverseTable],
        row_model_name="AssetUniverse",
    )
    result = create_model(runtime.context, model=AssetUniverseTable, values=values)
    rows = operation_result_rows(result)
    if not rows:
        raise RuntimeError("Asset Universe create returned no row.")
    return AssetUniverse.model_validate(rows[0])


def get_asset_universe(universe_uid: uuid.UUID | str) -> AssetUniverse | None:
    _start_runtime()
    return AssetUniverse.get_by_uid(universe_uid)


def get_asset_universe_by_source_uid(source_uid: uuid.UUID | str) -> AssetUniverse | None:
    _start_runtime()
    rows = AssetUniverse.filter(source_uid=str(source_uid), limit=2)
    if len(rows) > 1:
        raise RuntimeError(f"Universe source {source_uid!s} is linked to multiple Universes.")
    return rows[0] if rows else None


def set_asset_universe_locked(universe_uid: uuid.UUID | str, *, is_locked: bool) -> AssetUniverse:
    if get_asset_universe(universe_uid) is None:
        raise LookupError(f"Asset Universe {universe_uid!s} does not exist.")
    return AssetUniverse.update(
        universe_uid,
        {"is_locked": bool(is_locked), "updated_at": utc_now()},
    )


__all__ = [
    "AssetUniverse",
    "AssetUniverseTable",
    "create_asset_universe_row",
    "get_asset_universe",
    "get_asset_universe_by_source_uid",
    "set_asset_universe_locked",
]
