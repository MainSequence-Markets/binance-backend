from __future__ import annotations

"""Storage-first ``PlatformTimeIndexMetaTable`` declarations for Binance bar DataNodes.

Each class is the single source of truth for one bar table's column schema, dtypes,
descriptions, time index, and identity. The DataNodes in ``binance_bars.py`` bind to these
output tables (via ``_required_output_table()`` for the fixed-identity imbalance table, or via
``output_table=`` for the per-frequency kline and trade-time tables). Alembic migrations register
the declarations before an updater runs.

These mirror the ms-markets storage pattern (``msm/data_nodes/storage.py``): subclass the
``MarketsTimeIndexMetaTableMixin, ProjectBase`` time-indexed bases, declare ``time_index`` +
``asset_identifier`` + the payload columns. Project-owned tables declare
``__markets_base_identifier__``; ms-markets derives the active namespaced logical identifier. The
per-frequency kline/trade tables set ``__cadence__`` to the bar interval (``1m``, ``1h``, ``1d`` …).
"""

import datetime as dt
from functools import lru_cache
from typing import Any, ClassVar

from msm.models import AssetTable
from msm.settings import ASSET_IDENTIFIER_DIMENSION
from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from ..base import ProjectBase
from ..binance_raw_locations import normalize_frequency_id
from ..metatable_mixins import BinanceMarketsTimeIndexMetaTableMixin, ProjectStorageNameMixin


def _time_index_column() -> Mapped[dt.datetime]:
    return mapped_column(
        DateTime(timezone=True),
        nullable=False,
        sort_order=-2,  # The index columns come first, in index order.
        info={"label": "Time Index", "description": "Bar close time as a UTC timestamp."},
    )


def _asset_identifier_column() -> Mapped[str]:
    """ms-markets ``asset_identifier`` dimension column (holds the asset ``unique_identifier`` value).

    Matches the platform ``AssetIndexedUpdater`` contract (``asset_identity_dimension`` ==
    ``ASSET_IDENTIFIER_DIMENSION``) so these bar tables are read like every other ms-markets
    asset-indexed time series. The value is still the asset ``unique_identifier``, kept as a plain
    (auto-named) ``sqlalchemy.ForeignKey`` to ``AssetTable.unique_identifier``.
    """

    return mapped_column(
        String(255),
        ForeignKey(AssetTable.__table__.c.unique_identifier, ondelete="RESTRICT"),
        nullable=False,
        sort_order=-1,
        info={
            "label": "Asset Identifier",
            "description": "Binance asset unique identifier, for example BTC/USDT__BINANCE.",
        },
    )


class _BinanceKlineBarsColumns:
    """Shared column schema for Binance kline bar tables (one concrete table per frequency).

    Plain (non-MetaTable) mixin: it must NOT inherit ``MarketsTimeIndexMetaTableMixin``/``ProjectBase``,
    because ms-markets 0.0.32 runs ``__init_subclass__`` on every such subclass and requires each to
    declare its own authored identity — an abstract shared base cannot. The per-frequency
    factory combines this mixin with the Markets bases and supplies the identifier.
    """

    __project_storage_concept__: ClassVar[str] = "barskl"
    __time_index_name__: ClassVar[str] = "time_index"
    __index_names__: ClassVar[list[str]] = ["time_index", ASSET_IDENTIFIER_DIMENSION]

    time_index: Mapped[dt.datetime] = _time_index_column()

    @declared_attr
    def asset_identifier(cls) -> Mapped[str]:
        # Declared per table: SQLAlchemy copies a mixin's plain column with its key as text, which
        # ``ProjectBase``'s metadata, without Markets tables, cannot resolve.
        return _asset_identifier_column()

    open: Mapped[float] = mapped_column(Float, info={"label": "Open", "description": "Bar open price."})
    high: Mapped[float] = mapped_column(Float, info={"label": "High", "description": "Bar high price."})
    low: Mapped[float] = mapped_column(Float, info={"label": "Low", "description": "Bar low price."})
    close: Mapped[float] = mapped_column(Float, info={"label": "Close", "description": "Bar close price."})
    volume: Mapped[float] = mapped_column(
        Float, info={"label": "Volume", "description": "Base-asset traded volume."}
    )
    quote_asset_volume: Mapped[float] = mapped_column(
        Float,
        info={"label": "Quote Volume", "description": "Quote-asset traded volume from Binance klines."},
    )
    number_of_trades: Mapped[float] = mapped_column(
        Float, info={"label": "Trades", "description": "Number of trades in the Binance kline."}
    )
    taker_buy_base_asset_volume: Mapped[float] = mapped_column(
        Float,
        info={"label": "Taker Buy Base Volume", "description": "Taker-buy base volume from Binance klines."},
    )
    taker_buy_quote_asset_volume: Mapped[float] = mapped_column(
        Float,
        info={
            "label": "Taker Buy Quote Volume",
            "description": "Taker-buy quote volume from Binance klines.",
        },
    )
    open_time: Mapped[int] = mapped_column(
        BigInteger,
        info={
            "label": "Open Time",
            "description": "Opening timestamp reported by Binance for the bar as UTC epoch nanoseconds.",
        },
    )


class _BinanceTradeTimeBarsColumns:
    """Shared column schema for Binance trade-derived time-bar tables (one table per frequency).

    Plain (non-MetaTable) mixin — see ``_BinanceKlineBarsColumns`` for why it does not inherit the
    Markets bases. The per-frequency factory combines it with the Markets bases and the identifier.
    """

    __project_storage_concept__: ClassVar[str] = "barstrd"
    __time_index_name__: ClassVar[str] = "time_index"
    __index_names__: ClassVar[list[str]] = ["time_index", ASSET_IDENTIFIER_DIMENSION]

    time_index: Mapped[dt.datetime] = _time_index_column()

    @declared_attr
    def asset_identifier(cls) -> Mapped[str]:
        # Declared per table: SQLAlchemy copies a mixin's plain column with its key as text, which
        # ``ProjectBase``'s metadata, without Markets tables, cannot resolve.
        return _asset_identifier_column()

    open: Mapped[float] = mapped_column(Float, info={"label": "Open", "description": "Bar open price."})
    high: Mapped[float] = mapped_column(Float, info={"label": "High", "description": "Bar high price."})
    low: Mapped[float] = mapped_column(Float, info={"label": "Low", "description": "Bar low price."})
    close: Mapped[float] = mapped_column(Float, info={"label": "Close", "description": "Bar close price."})
    volume: Mapped[float] = mapped_column(
        Float, info={"label": "Volume", "description": "Base-asset traded volume."}
    )
    vwap: Mapped[float] = mapped_column(
        Float, info={"label": "VWAP", "description": "Volume-weighted average trade price."}
    )
    open_time: Mapped[int] = mapped_column(
        BigInteger,
        info={
            "label": "Open Time",
            "description": (
                "Floored bar start time derived from the raw trade timestamps as UTC epoch nanoseconds."
            ),
        },
    )


class BinanceTradeImbalanceBarsStorage(
    ProjectStorageNameMixin, BinanceMarketsTimeIndexMetaTableMixin, ProjectBase
):
    """Binance information-driven (tick-rule imbalance) bars keyed by asset unique identifier."""

    __project_storage_concept__: ClassVar[str] = "barsimb"
    __markets_base_identifier__: ClassVar[str] = "binance_trade_imbalance_bars"
    __metatable_description__ = (
        "Information-driven Binance trade bars closed by signed-volume imbalance for each canonical "
        "asset and observation timestamp."
    )
    __metatable_extra_hash_components__: ClassVar[dict[str, Any]] = {
        "storage_name": "binance_trade_imbalance_bars",
    }
    __time_index_name__: ClassVar[str] = "time_index"
    __index_names__: ClassVar[list[str]] = ["time_index", ASSET_IDENTIFIER_DIMENSION]

    time_index: Mapped[dt.datetime] = _time_index_column()
    asset_identifier: Mapped[str] = _asset_identifier_column()
    open: Mapped[float] = mapped_column(Float, info={"label": "Open", "description": "Bar open price."})
    high: Mapped[float] = mapped_column(Float, info={"label": "High", "description": "Bar high price."})
    low: Mapped[float] = mapped_column(Float, info={"label": "Low", "description": "Bar low price."})
    close: Mapped[float] = mapped_column(Float, info={"label": "Close", "description": "Bar close price."})
    volume: Mapped[float] = mapped_column(
        Float, info={"label": "Volume", "description": "Base-asset traded volume."}
    )
    vwap: Mapped[float] = mapped_column(
        Float, info={"label": "VWAP", "description": "Volume-weighted average trade price."}
    )
    open_time: Mapped[int] = mapped_column(
        BigInteger,
        info={
            "label": "Open Time",
            "description": (
                "Timestamp of the first trade included in the information bar as UTC epoch nanoseconds."
            ),
        },
    )
    imbalance_at_close: Mapped[float] = mapped_column(
        Float,
        info={
            "label": "Imbalance At Close",
            "description": "Signed volume imbalance that triggered the completed bar.",
        },
    )


@lru_cache(maxsize=None)
def _build_kline_bars_storage(normalized: str) -> type:
    identifier = f"binance_{normalized}_kline_bars"
    return type(
        f"BinanceKlineBarsStorage_{normalized}",
        (_BinanceKlineBarsColumns, ProjectStorageNameMixin, BinanceMarketsTimeIndexMetaTableMixin, ProjectBase),
        {
            "__markets_base_identifier__": identifier,
            "__cadence__": normalized,
            "__metatable_description__": (
                f"Binance exchange kline bars at {normalized} cadence for each canonical asset and "
                "bar-close timestamp."
            ),
        },
    )


def kline_bars_storage(frequency_id: str) -> type[_BinanceKlineBarsColumns]:
    """Return the kline StorageTable class for ``frequency_id`` (memoised, one class per frequency).

    The identifier preserves the existing ``binance_<frequency>_kline_bars`` table name. The cache key
    is the *normalized* frequency so aliases (``1day`` / ``1d``) resolve to one class.
    """

    return _build_kline_bars_storage(normalize_frequency_id(frequency_id))


@lru_cache(maxsize=None)
def _build_trade_time_bars_storage(normalized: str) -> type:
    identifier = f"binance_{normalized}_trade_bars"
    return type(
        f"BinanceTradeTimeBarsStorage_{normalized}",
        (_BinanceTradeTimeBarsColumns, ProjectStorageNameMixin, BinanceMarketsTimeIndexMetaTableMixin, ProjectBase),
        {
            "__markets_base_identifier__": identifier,
            "__cadence__": normalized,
            "__metatable_description__": (
                f"Binance trade-derived OHLCV bars at {normalized} cadence for each canonical asset "
                "and bar-close timestamp."
            ),
        },
    )


def trade_time_bars_storage(frequency_id: str) -> type[_BinanceTradeTimeBarsColumns]:
    """Return the trade-time-bar StorageTable class for ``frequency_id`` (memoised, one per freq).

    Preserves the existing ``binance_<frequency>_trade_bars`` table name. The cache key is the
    *normalized* frequency so aliases (``1day`` / ``1d``) resolve to one class.
    """

    return _build_trade_time_bars_storage(normalize_frequency_id(frequency_id))


# Pinned set of supported bar frequencies (normalized form). Per ADR 0006 (Option 1), the project
# registers one StorageTable per frequency, so the migration provider needs a fixed, enumerable
# model list. Adding a frequency here requires a new project migration revision before that
# frequency can run.
SUPPORTED_BAR_FREQUENCIES: tuple[str, ...] = ("1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w")


def is_supported_bar_frequency(frequency_id: str) -> bool:
    """Return whether ``frequency_id`` (any alias) maps to a migrated, supported bar frequency."""

    return normalize_frequency_id(frequency_id) in SUPPORTED_BAR_FREQUENCIES


def kline_bars_storage_models() -> list[type[_BinanceKlineBarsColumns]]:
    """Concrete kline StorageTable classes for every supported frequency."""

    return [kline_bars_storage(freq) for freq in SUPPORTED_BAR_FREQUENCIES]


def trade_time_bars_storage_models() -> list[type[_BinanceTradeTimeBarsColumns]]:
    """Concrete trade-time-bar StorageTable classes for every supported frequency."""

    return [trade_time_bars_storage(freq) for freq in SUPPORTED_BAR_FREQUENCIES]


def binance_bars_storage_models() -> list[type]:
    """All optional Binance bar StorageTables.

    This is not the default migration provider scope. Use it only when an explicit operation needs to
    enumerate every supported bar storage class.
    """

    return [
        *kline_bars_storage_models(),
        *trade_time_bars_storage_models(),
        BinanceTradeImbalanceBarsStorage,
    ]


__all__ = [
    "SUPPORTED_BAR_FREQUENCIES",
    "BinanceTradeImbalanceBarsStorage",
    "binance_bars_storage_models",
    "is_supported_bar_frequency",
    "kline_bars_storage",
    "kline_bars_storage_models",
    "trade_time_bars_storage",
    "trade_time_bars_storage_models",
]
