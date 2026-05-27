from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from typing import Any, ClassVar

from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from mainsequence.client.exceptions import ConflictError
from mainsequence.client.models_metatables import MetaTable
from msm.api.base import operation_result_rows
from msm.base import (
    MarketsBase,
    MarketsMetaTableMixin,
    markets_fk_name,
    markets_index_name,
    markets_table_args,
)
from msm.models import AssetTable
from msm.repositories.base import MarketsRepositoryContext
from msm.repositories.crud import upsert_model

from ..settings import BINANCE_MARKET_TYPE, BINANCE_VENUE
from .msm_runtime import create_spot_markets_runtime


BINANCE_SPOT_ASSET_FAMILY = "spot"


class BinanceAssetCharacteristicsTable(MarketsMetaTableMixin, MarketsBase):
    """Binance-owned asset details stored outside generic ms-markets tables."""

    __metatable_identifier__ = "BinanceAssetCharacteristics"
    __table_args__ = markets_table_args(
        __metatable_identifier__,
        Index(
            markets_index_name(
                __metatable_identifier__,
                "asset_unique_identifier",
                unique=True,
            ),
            "asset_unique_identifier",
            unique=True,
        ),
        Index(
            markets_index_name(__metatable_identifier__, "binance_symbol"),
            "binance_symbol",
        ),
        Index(
            markets_index_name(__metatable_identifier__, "asset_kind"),
            "asset_kind",
        ),
    )

    asset_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            f"{AssetTable.__table__.fullname}.uid",
            name=markets_fk_name(__metatable_identifier__, "Asset", "asset_uid"),
            ondelete="CASCADE",
        ),
        primary_key=True,
        nullable=False,
    )
    asset_unique_identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    asset_family: Mapped[str] = mapped_column(String(32), nullable=False)
    venue: Mapped[str] = mapped_column(String(64), nullable=False)
    market_type: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    binance_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    display_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    base_asset_unique_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    quote_asset_unique_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_spot_trading_allowed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_margin_trading_allowed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    source_retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    last_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )


class BinanceAssetCharacteristics(BaseModel):
    """Typed Binance-specific sidecar row keyed 1:1 to an asset UID."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    __table__: ClassVar[type[BinanceAssetCharacteristicsTable]] = (
        BinanceAssetCharacteristicsTable
    )
    __upsert_keys__: ClassVar[tuple[str, ...]] = ("asset_uid",)

    uid: uuid.UUID = Field(validation_alias=AliasChoices("uid", "asset_uid"))
    asset_uid: uuid.UUID
    asset_unique_identifier: str
    asset_family: str
    venue: str
    market_type: str
    asset_kind: str
    binance_symbol: str | None = None
    display_symbol: str | None = None
    status: str | None = None
    base_asset_unique_identifier: str | None = None
    quote_asset_unique_identifier: str | None = None
    is_spot_trading_allowed: bool | None = None
    is_margin_trading_allowed: bool | None = None
    source_retrieved_at: dt.datetime
    last_seen_at: dt.datetime


def _normalize_timestamp(value: dt.datetime | None) -> dt.datetime:
    resolved = value or dt.datetime.now(dt.timezone.utc)
    if resolved.tzinfo is None:
        return resolved.replace(tzinfo=dt.timezone.utc)
    return resolved.astimezone(dt.timezone.utc)


def _clean_filters(filters: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in filters.items() if value not in (None, "")}


def _registered_meta_table_filter_candidates() -> list[dict[str, Any]]:
    base_filters: dict[str, Any] = {
        "identifier": getattr(
            BinanceAssetCharacteristicsTable,
            "__metatable_identifier__",
            BinanceAssetCharacteristicsTable.__name__,
        ),
        "namespace": getattr(BinanceAssetCharacteristicsTable, "__metatable_namespace__", None),
        "management_mode": "platform_managed",
    }
    table_name = BinanceAssetCharacteristicsTable.__table__.name
    return [
        _clean_filters({**base_filters, "physical_table_name": table_name}),
        _clean_filters({**base_filters, "storage_hash": table_name}),
    ]


def _resolve_registered_meta_table(
    *,
    timeout: int | float | tuple[float, float] | None = None,
) -> MetaTable | None:
    matched_meta_table: MetaTable | None = None
    for filters in _registered_meta_table_filter_candidates():
        matches = MetaTable.filter(timeout=timeout, **filters)
        if not matches:
            continue
        if len(matches) > 1:
            raise LookupError(
                "Multiple registered BinanceAssetCharacteristics MetaTables matched "
                f"filters {filters!r}."
            )
        matched_meta_table = matches[0]
        break
    return matched_meta_table


def ensure_binance_asset_characteristics_context(
    *,
    spot_runtime: Any | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> MarketsRepositoryContext:
    runtime = spot_runtime or create_spot_markets_runtime(timeout=timeout)
    target_mapping = {
        str(fullname): str(meta_table_uid)
        for fullname, meta_table_uid in getattr(
            runtime,
            "target_meta_table_uid_by_fullname",
            {},
        ).items()
    }
    if not target_mapping:
        raise RuntimeError(
            "Spot markets runtime did not expose registered MetaTable mappings for "
            "BinanceAssetCharacteristics bootstrap."
        )

    table_fullname = str(BinanceAssetCharacteristicsTable.__table__.fullname)
    if table_fullname not in target_mapping:
        meta_table = _resolve_registered_meta_table(timeout=timeout)
        if meta_table is None:
            try:
                meta_table = BinanceAssetCharacteristicsTable.register(
                    target_meta_table_uid_by_fullname=target_mapping,
                    introspect=False,
                    timeout=timeout,
                )
            except ConflictError:
                meta_table = _resolve_registered_meta_table(timeout=timeout)
                if meta_table is None:
                    raise
        target_mapping[table_fullname] = str(meta_table.uid)

    return MarketsRepositoryContext(
        target_meta_table_uid_by_fullname=target_mapping,
        timeout=timeout,
        namespace=getattr(runtime, "namespace", None),
    )


def _upsert_characteristics_row(
    *,
    context: MarketsRepositoryContext,
    values: Mapping[str, Any],
) -> BinanceAssetCharacteristics:
    result = upsert_model(
        context,
        model=BinanceAssetCharacteristicsTable,
        values=dict(values),
        conflict_columns=BinanceAssetCharacteristics.__upsert_keys__,
    )
    rows = operation_result_rows(result)
    if not rows:
        raise LookupError(
            "BinanceAssetCharacteristics upsert did not return a row for "
            f"{values.get('asset_unique_identifier')!r}."
        )
    return BinanceAssetCharacteristics.model_validate(rows[0])


def write_binance_spot_asset_characteristics(
    *,
    plan: Any,
    currencies_by_unique_identifier: Mapping[str, Any],
    spot_pairs_by_unique_identifier: Mapping[str, Any],
    spot_runtime: Any | None = None,
    source_retrieved_at: dt.datetime | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> dict[str, BinanceAssetCharacteristics]:
    context = ensure_binance_asset_characteristics_context(
        spot_runtime=spot_runtime,
        timeout=timeout,
    )
    observed_at = _normalize_timestamp(source_retrieved_at or getattr(plan, "generated_at", None))
    written_rows: dict[str, BinanceAssetCharacteristics] = {}

    for currency in plan.currencies:
        asset = currencies_by_unique_identifier[currency.unique_identifier]
        row = _upsert_characteristics_row(
            context=context,
            values={
                "asset_uid": asset.uid,
                "asset_unique_identifier": currency.unique_identifier,
                "asset_family": BINANCE_SPOT_ASSET_FAMILY,
                "venue": BINANCE_VENUE,
                "market_type": BINANCE_MARKET_TYPE,
                "asset_kind": "currency",
                "binance_symbol": None,
                "display_symbol": currency.asset_symbol,
                "status": None,
                "base_asset_unique_identifier": None,
                "quote_asset_unique_identifier": None,
                "is_spot_trading_allowed": None,
                "is_margin_trading_allowed": None,
                "source_retrieved_at": observed_at,
                "last_seen_at": observed_at,
            },
        )
        written_rows[row.asset_unique_identifier] = row

    for spot_pair in plan.spot_pairs:
        asset = spot_pairs_by_unique_identifier[spot_pair.unique_identifier]
        row = _upsert_characteristics_row(
            context=context,
            values={
                "asset_uid": asset.uid,
                "asset_unique_identifier": spot_pair.unique_identifier,
                "asset_family": BINANCE_SPOT_ASSET_FAMILY,
                "venue": BINANCE_VENUE,
                "market_type": BINANCE_MARKET_TYPE,
                "asset_kind": "spot",
                "binance_symbol": spot_pair.symbol,
                "display_symbol": f"{spot_pair.base_asset_symbol}/{spot_pair.quote_asset_symbol}",
                "status": spot_pair.status,
                "base_asset_unique_identifier": spot_pair.base_asset_unique_identifier,
                "quote_asset_unique_identifier": spot_pair.quote_asset_unique_identifier,
                "is_spot_trading_allowed": spot_pair.is_spot_trading_allowed,
                "is_margin_trading_allowed": spot_pair.is_margin_trading_allowed,
                "source_retrieved_at": observed_at,
                "last_seen_at": observed_at,
            },
        )
        written_rows[row.asset_unique_identifier] = row

    return written_rows


__all__ = [
    "BINANCE_SPOT_ASSET_FAMILY",
    "BinanceAssetCharacteristics",
    "BinanceAssetCharacteristicsTable",
    "ensure_binance_asset_characteristics_context",
    "write_binance_spot_asset_characteristics",
]
