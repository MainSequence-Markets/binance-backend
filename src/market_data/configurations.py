"""Durable Binance bar profiles that hide physical TimeIndexMetaTable identity.

Like Alpaca's bar configuration resource, this row is the user-facing dependency.
The selected profile deterministically resolves the already-migrated storage class;
callers never provide or persist a TimeIndexMetaTable UID.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from msm.api.base import MarketsMetaTableRow, operation_result_rows
from msm.base import MarketsBase, markets_table_args, new_markets_uid
from pydantic import ConfigDict
from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, String, Text, func, or_, select
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from src.metatables import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin

BarKind = Literal["trade_time"]
BAR_KINDS: tuple[BarKind, ...] = ("trade_time",)
SUPPORTED_PORTFOLIO_BAR_FREQUENCIES: tuple[str, ...] = ("1d",)
UTC = dt.timezone.utc
_UNSET = object()


def utc_now() -> dt.datetime:
    return dt.datetime.now(UTC).replace(microsecond=0)


class BinanceBarsConfigurationTable(
    ProjectStorageNameMixin,
    BinanceMarketsMetaTableMixin,
    MarketsBase,
):
    """One reusable domain-level Binance bars dataset profile."""

    __project_storage_concept__ = "bars_configuration"
    __markets_base_identifier__ = "BinanceBarsConfiguration"
    __metatable_description__ = (
        "Reusable Binance bars configurations. Each row selects one supported bar kind "
        "and frequency; that pair deterministically resolves an already-migrated shared "
        "TimeIndexMetaTable without exposing its UID to users."
    )
    __table_args__ = markets_table_args(
        "BinanceBarsConfiguration",
        CheckConstraint("bar_kind = 'trade_time'", name="trade_time_bars_only"),
        CheckConstraint("frequency_id = '1d'", name="daily_bars_only"),
        Index(None, "name"),
        Index(None, "enabled"),
        Index(None, "bar_kind", "frequency_id", unique=True),
    )

    uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_markets_uid,
        info={
            "label": "Configuration UID",
            "description": "Stable user-facing Binance bars configuration identity.",
        },
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={"label": "Name", "description": "Human-readable bars configuration name."},
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        info={
            "label": "Description",
            "description": "Optional operator-facing description of the shared bars profile.",
        },
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        info={
            "label": "Enabled",
            "description": "Disabled configurations remain inspectable but cannot back portfolios.",
        },
    )
    bar_kind: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="trade_time",
        info={
            "label": "Bar Kind",
            "description": "Connector bar producer family; version one uses trade-derived time bars.",
        },
    )
    frequency_id: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="1d",
        info={
            "label": "Frequency",
            "description": "Normalized Binance bar frequency; version one uses daily bars.",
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
        info={"label": "Updated At", "description": "UTC timestamp of the latest change."},
    )


class BinanceBarsConfiguration(MarketsMetaTableRow):
    model_config = ConfigDict(extra="ignore", frozen=True)

    __table__: ClassVar[type[BinanceBarsConfigurationTable]] = BinanceBarsConfigurationTable
    __required_tables__: ClassVar[list[type[MarketsBase]]] = [BinanceBarsConfigurationTable]

    name: str
    description: str | None
    enabled: bool
    bar_kind: BarKind
    frequency_id: str
    created_at: dt.datetime
    updated_at: dt.datetime


@dataclass(frozen=True, slots=True)
class ResolvedBinanceBarsConfiguration:
    configuration: BinanceBarsConfiguration
    storage: type
    time_index_meta_table: Any


def _start_runtime() -> Any:
    from src.assets.msm_runtime import create_portfolio_markets_runtime

    return create_portfolio_markets_runtime()


def _name(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError("Bar configuration name must not be empty.")
    if len(normalized) > 255:
        raise ValueError("Bar configuration name must be at most 255 characters.")
    return normalized


def _description(value: str | None) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _profile(*, bar_kind: str, frequency_id: str) -> tuple[BarKind, str]:
    normalized_kind = str(bar_kind or "").strip().lower()
    normalized_frequency = str(frequency_id or "").strip().lower()
    if normalized_kind not in BAR_KINDS:
        raise ValueError("Version one supports only bar_kind='trade_time'.")
    if normalized_frequency not in SUPPORTED_PORTFOLIO_BAR_FREQUENCIES:
        raise ValueError("Version one supports only frequency_id='1d'.")
    return normalized_kind, normalized_frequency  # type: ignore[return-value]


def _create_row(values: dict[str, Any]) -> BinanceBarsConfiguration:
    from msm.bootstrap import resolve_runtime
    from msm.repositories.crud import create_model

    runtime = resolve_runtime(
        models=[BinanceBarsConfigurationTable],
        row_model_name="BinanceBarsConfiguration",
    )
    result = create_model(runtime.context, model=BinanceBarsConfigurationTable, values=values)
    rows = operation_result_rows(result)
    if not rows:
        raise RuntimeError("BinanceBarsConfiguration create returned no row.")
    return BinanceBarsConfiguration.model_validate(rows[0])


def create_bar_configuration(
    *,
    name: str,
    description: str | None = None,
    enabled: bool = True,
    bar_kind: str = "trade_time",
    frequency_id: str = "1d",
    uid: uuid.UUID | str | None = None,
) -> BinanceBarsConfiguration:
    kind, frequency = _profile(bar_kind=bar_kind, frequency_id=frequency_id)
    _start_runtime()
    existing = BinanceBarsConfiguration.filter(
        bar_kind=kind,
        frequency_id=frequency,
        limit=2,
    )
    if existing:
        raise ValueError(
            f"A Binance {kind}/{frequency} bars configuration already exists: {existing[0].uid}."
        )
    now = utc_now()
    return _create_row(
        {
            "uid": uuid.UUID(str(uid)) if uid is not None else new_markets_uid(),
            "name": _name(name),
            "description": _description(description),
            "enabled": bool(enabled),
            "bar_kind": kind,
            "frequency_id": frequency,
            "created_at": now,
            "updated_at": now,
        }
    )


def get_bar_configuration(
    configuration_uid: uuid.UUID | str,
) -> BinanceBarsConfiguration | None:
    _start_runtime()
    return BinanceBarsConfiguration.get_by_uid(configuration_uid)


def list_bar_configurations(
    *,
    limit: int = 25,
    offset: int = 0,
    search: str | None = None,
    enabled: bool | None = None,
    ordering: str = "name",
) -> tuple[list[BinanceBarsConfiguration], int]:
    from msm.bootstrap import resolve_runtime
    from msm.repositories.base import compile_markets_statement, execute_markets_operation

    if not 1 <= int(limit) <= 100:
        raise ValueError("limit must be between 1 and 100.")
    if int(offset) < 0:
        raise ValueError("offset must be non-negative.")
    _start_runtime()
    runtime = resolve_runtime(
        models=[BinanceBarsConfigurationTable],
        row_model_name="BinanceBarsConfiguration",
    )
    statement = select(BinanceBarsConfigurationTable)
    if enabled is not None:
        statement = statement.where(BinanceBarsConfigurationTable.enabled.is_(enabled))
    if search:
        pattern = f"%{str(search).strip()}%"
        statement = statement.where(
            or_(
                BinanceBarsConfigurationTable.name.ilike(pattern),
                BinanceBarsConfigurationTable.description.ilike(pattern),
            )
        )
    count_statement = select(func.count().label("count")).select_from(
        statement.order_by(None).subquery()
    )
    descending = ordering.startswith("-")
    key = ordering.removeprefix("-")
    columns = {
        "name": BinanceBarsConfigurationTable.name,
        "updated_at": BinanceBarsConfigurationTable.updated_at,
        "frequency_id": BinanceBarsConfigurationTable.frequency_id,
    }
    if key not in columns:
        raise ValueError(f"Unsupported bar configuration ordering {ordering!r}.")
    order = columns[key].desc() if descending else columns[key].asc()
    page = compile_markets_statement(
        statement.order_by(order, BinanceBarsConfigurationTable.uid.asc())
        .limit(limit)
        .offset(offset),
        context=runtime.context,
        operation="select",
        models=[BinanceBarsConfigurationTable],
        access="read",
    )
    count = compile_markets_statement(
        count_statement,
        context=runtime.context,
        operation="select",
        models=[BinanceBarsConfigurationTable],
        access="read",
    )
    rows = [
        BinanceBarsConfiguration.model_validate(row)
        for row in operation_result_rows(
            execute_markets_operation(page, context=runtime.context)
        )
    ]
    count_rows = operation_result_rows(
        execute_markets_operation(count, context=runtime.context)
    )
    return rows, int(count_rows[0].get("count", 0)) if count_rows else 0


def update_bar_configuration(
    configuration_uid: uuid.UUID | str,
    *,
    name: str | None = None,
    description: str | None | object = _UNSET,
    enabled: bool | None = None,
    bar_kind: str | None = None,
    frequency_id: str | None = None,
) -> BinanceBarsConfiguration:
    current = get_bar_configuration(configuration_uid)
    if current is None:
        raise LookupError(f"Bars configuration {configuration_uid!s} does not exist.")
    kind, frequency = _profile(
        bar_kind=bar_kind or current.bar_kind,
        frequency_id=frequency_id or current.frequency_id,
    )
    values: dict[str, Any] = {"updated_at": utc_now()}
    if name is not None:
        values["name"] = _name(name)
    if description is not _UNSET:
        values["description"] = _description(
            description if isinstance(description, str) else None
        )
    if enabled is not None:
        values["enabled"] = bool(enabled)
    if bar_kind is not None:
        values["bar_kind"] = kind
    if frequency_id is not None:
        values["frequency_id"] = frequency
    return BinanceBarsConfiguration.update(configuration_uid, values)


def delete_bar_configuration(configuration_uid: uuid.UUID | str) -> dict[str, Any]:
    current = get_bar_configuration(configuration_uid)
    if current is None:
        raise LookupError(f"Bars configuration {configuration_uid!s} does not exist.")
    from src.portfolios.configurations import BinanceMarketCapPortfolioConfiguration

    if BinanceMarketCapPortfolioConfiguration.filter(
        bars_configuration_uid=str(current.uid),
        limit=1,
    ):
        raise ValueError("Bars configuration is referenced by a portfolio configuration.")
    return BinanceBarsConfiguration.delete(configuration_uid)


def resolve_bar_configuration(
    configuration_uid: uuid.UUID | str,
) -> ResolvedBinanceBarsConfiguration:
    configuration = get_bar_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Bars configuration {configuration_uid!s} does not exist.")
    if not configuration.enabled:
        raise ValueError(f"Bars configuration {configuration_uid!s} is disabled.")
    kind, frequency = _profile(
        bar_kind=configuration.bar_kind,
        frequency_id=configuration.frequency_id,
    )
    if kind != "trade_time":  # pragma: no cover - protected by the profile contract.
        raise ValueError(f"Unsupported Binance bar kind {kind!r}.")
    from src.data_nodes.binance_bars_storage import trade_time_bars_storage

    storage = trade_time_bars_storage(frequency)
    return ResolvedBinanceBarsConfiguration(
        configuration=configuration,
        storage=storage,
        time_index_meta_table=storage.get_time_index_meta_table(),
    )


def project_market_data_configuration_models() -> list[type[MarketsBase]]:
    return [BinanceBarsConfigurationTable]


__all__ = [
    "BAR_KINDS",
    "SUPPORTED_PORTFOLIO_BAR_FREQUENCIES",
    "BarKind",
    "BinanceBarsConfiguration",
    "BinanceBarsConfigurationTable",
    "ResolvedBinanceBarsConfiguration",
    "create_bar_configuration",
    "delete_bar_configuration",
    "get_bar_configuration",
    "list_bar_configurations",
    "project_market_data_configuration_models",
    "resolve_bar_configuration",
    "update_bar_configuration",
]
