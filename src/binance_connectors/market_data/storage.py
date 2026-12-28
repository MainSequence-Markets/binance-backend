"""Storage-first MetaTable classes for Binance OHLCV instrument bars.

Table identity (one physical table per ``(frequency_id, feed, adjustment)`` triple) mirrors the
old behavior, where the node minted a distinct table per triple via
``DataNodeMetaData(identifier="binance_instrument_bars_{freq}_{feed}_{adj}")``. Here that identity is
encoded by a dedicated storage class whose ``__metatable_identifier__`` is the *same* legacy
string, so the registered DataNode identifier (``binance_instrument_bars_1d_spot_raw``) is preserved.

To add another supported triple:
  1. add a storage class mirroring ``BinanceInstrumentBars1dSpotRawStorage`` with its own
     ``__metatable_identifier__ = "binance_instrument_bars_<freq>_<feed>_<adj>"``;
  2. register it in ``BINANCE_INSTRUMENT_BARS_STORAGE_BY_TRIPLE``;
  3. generate + run a migration revision so the table exists before any write.
"""

from __future__ import annotations

import datetime
from typing import ClassVar

from msm.base import MarketsTimeIndexMetaTableMixin
from msm.models.assets.core import AssetTable
from msm.settings import ASSET_IDENTIFIER_DIMENSION
from sqlalchemy import DateTime, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from binance_connectors.base import ProjectBase
from binance_connectors.metatables import BinanceMarketsTimeIndexMetaTableMixin

# Project-owned SQLAlchemy table-name segment so physical tables are namespaced to this project
# instead of the library default ``ms_markets``. This only affects physical table names; the
# logical ``__metatable_identifier__`` remains the globally unique runtime identity.
from binance_connectors.settings import PROJECT_NAMESPACE_SLUG
from metatables import schema_table_name

BINANCE_CONNECTORS_STORAGE_APP = PROJECT_NAMESPACE_SLUG

_ASSET_IDENTIFIER_FK = AssetTable.__table__.c.unique_identifier
_BARS_1D_SPOT_RAW_TABLE_NAME = schema_table_name(
    BINANCE_CONNECTORS_STORAGE_APP,
    "bars_1d_spot_raw",
)
_BARS_1D_USDM_RAW_TABLE_NAME = schema_table_name(
    BINANCE_CONNECTORS_STORAGE_APP,
    "bars_1d_usdm_raw",
)

_BAR_LABELS = ["crypto", "prices", "binance"]


def _daily_bar_column_info(*, price_basis: str, volume_basis: str) -> dict[str, dict[str, str]]:
    """Column ``info`` of one daily bars table, worded for its corporate-action adjustment.

    Each call returns new dicts because every table's columns need their own ``info``.
    """

    def price(meaning: str) -> str:
        return (
            f"{meaning}, in quote currency per unit, {price_basis}; null when Binance reports none."
        )

    return {
        "time_index": {
            "label": "Bar close time",
            "description": ("Exclusive close of the UTC day at the following midnight."),
        },
        "open_time": {
            "label": "Bar open time",
            "description": (
                "Open of the CRYPTO_24_7 session the bar covers, 00:00 UTC, stored in UTC."
            ),
        },
        "asset_identifier": {
            "label": "Asset identifier",
            "description": (
                "Main Sequence unique identifier of the instrument, BINANCE:: "
                "followed by its Binance asset UUID."
            ),
        },
        "open": {"label": "Open", "description": price("Opening price of the day")},
        "high": {"label": "High", "description": price("Highest price of the day")},
        "low": {"label": "Low", "description": price("Lowest price of the day")},
        "close": {"label": "Close", "description": price("Closing price of the day")},
        "volume": {
            "label": "Volume",
            "description": (
                f"Volume traded during the day, {volume_basis}; null when Binance reports none."
            ),
        },
        "trade_count": {
            "label": "Trade count",
            "description": (
                "Number of trades the feed reported during the day; null when Binance reports none."
            ),
        },
        "vwap": {"label": "VWAP", "description": price("Volume-weighted average price of the day")},
    }


_SPOT_RAW_COLUMN_INFO = _daily_bar_column_info(
    price_basis="quoted in the configured currency",
    volume_basis="in base units",
)
_USDM_RAW_COLUMN_INFO = _daily_bar_column_info(
    price_basis="unadjusted",
    volume_basis="in contract units",
)


class BinanceInstrumentBars1dSpotRawStorage(BinanceMarketsTimeIndexMetaTableMixin, ProjectBase):
    """Daily (1d) SPOT-feed, all-adjustment Binance instrument OHLCV bars."""

    __markets_storage_app__ = BINANCE_CONNECTORS_STORAGE_APP
    __tablename__ = _BARS_1D_SPOT_RAW_TABLE_NAME
    __metatable_identifier__ = "binance_instrument_bars_1d_spot_raw"
    __metatable_extra_hash_components__ = {
        "feed": "spot",
        "adjustment": "raw",
    }
    __metatable_description__ = (
        "One unadjusted Binance OHLCV bar per instrument and UTC day, indexed by the close."
    )
    __metatable_labels__ = _BAR_LABELS
    __time_index_name__: ClassVar[str] = "time_index"
    __cadence__: ClassVar[str] = "1d"
    __index_names__: ClassVar[list[str]] = ["time_index", ASSET_IDENTIFIER_DIMENSION]

    time_index: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, info=_SPOT_RAW_COLUMN_INFO["time_index"]
    )
    open_time: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, info=_SPOT_RAW_COLUMN_INFO["open_time"]
    )
    asset_identifier: Mapped[str] = mapped_column(
        String(255),
        ForeignKey(_ASSET_IDENTIFIER_FK, ondelete="RESTRICT"),
        nullable=False,
        info=_SPOT_RAW_COLUMN_INFO["asset_identifier"],
    )
    open: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_SPOT_RAW_COLUMN_INFO["open"]
    )
    high: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_SPOT_RAW_COLUMN_INFO["high"]
    )
    low: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_SPOT_RAW_COLUMN_INFO["low"]
    )
    close: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_SPOT_RAW_COLUMN_INFO["close"]
    )
    volume: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_SPOT_RAW_COLUMN_INFO["volume"]
    )
    trade_count: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_SPOT_RAW_COLUMN_INFO["trade_count"]
    )
    vwap: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_SPOT_RAW_COLUMN_INFO["vwap"]
    )


class BinanceInstrumentBars1dUsdmRawStorage(BinanceMarketsTimeIndexMetaTableMixin, ProjectBase):
    """Daily (1d) USD-M-feed, raw-adjustment Binance instrument OHLCV bars."""

    __markets_storage_app__ = BINANCE_CONNECTORS_STORAGE_APP
    __tablename__ = _BARS_1D_USDM_RAW_TABLE_NAME
    __metatable_identifier__ = "binance_instrument_bars_1d_usdm_raw"
    __metatable_extra_hash_components__ = {
        "feed": "usdm",
        "adjustment": "raw",
    }
    __metatable_description__ = (
        "One unadjusted Binance OHLCV bar per instrument and UTC day, indexed by the close."
    )
    __metatable_labels__ = _BAR_LABELS
    __time_index_name__: ClassVar[str] = "time_index"
    __cadence__: ClassVar[str] = "1d"
    __index_names__: ClassVar[list[str]] = ["time_index", ASSET_IDENTIFIER_DIMENSION]

    time_index: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, info=_USDM_RAW_COLUMN_INFO["time_index"]
    )
    open_time: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, info=_USDM_RAW_COLUMN_INFO["open_time"]
    )
    asset_identifier: Mapped[str] = mapped_column(
        String(255),
        ForeignKey(_ASSET_IDENTIFIER_FK, ondelete="RESTRICT"),
        nullable=False,
        info=_USDM_RAW_COLUMN_INFO["asset_identifier"],
    )
    open: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_USDM_RAW_COLUMN_INFO["open"]
    )
    high: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_USDM_RAW_COLUMN_INFO["high"]
    )
    low: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_USDM_RAW_COLUMN_INFO["low"]
    )
    close: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_USDM_RAW_COLUMN_INFO["close"]
    )
    volume: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_USDM_RAW_COLUMN_INFO["volume"]
    )
    trade_count: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_USDM_RAW_COLUMN_INFO["trade_count"]
    )
    vwap: Mapped[float | None] = mapped_column(
        Float, nullable=True, info=_USDM_RAW_COLUMN_INFO["vwap"]
    )


# Registered (frequency_id, feed, adjustment) -> storage class. Add more triples deliberately
# (see module docstring).
BINANCE_INSTRUMENT_BARS_STORAGE_BY_TRIPLE: dict[
    tuple[str, str, str], type[MarketsTimeIndexMetaTableMixin]
] = {
    ("1d", "spot", "raw"): BinanceInstrumentBars1dSpotRawStorage,
    ("1d", "usdm", "raw"): BinanceInstrumentBars1dUsdmRawStorage,
}


def storage_for(
    frequency_id: str, feed: str, adjustment: str
) -> type[MarketsTimeIndexMetaTableMixin]:
    """Return the storage class for a normalized ``(frequency_id, feed, adjustment)`` triple.

    Raises a clear ``ValueError`` for an unregistered triple so callers fail loudly instead of
    silently writing into the wrong table. Register a new storage class + migration first.
    """
    key = (frequency_id, feed, adjustment)
    storage = BINANCE_INSTRUMENT_BARS_STORAGE_BY_TRIPLE.get(key)
    if storage is None:
        supported = ", ".join(
            "/".join(triple) for triple in sorted(BINANCE_INSTRUMENT_BARS_STORAGE_BY_TRIPLE)
        )
        raise ValueError(
            f"No Binance instrument bars storage registered for frequency/feed/adjustment "
            f"{frequency_id!r}/{feed!r}/{adjustment!r}. Supported: {supported}. Add a storage "
            "class + migration before publishing this triple."
        )
    return storage


def project_storage_models() -> list[type[MarketsTimeIndexMetaTableMixin]]:
    """All project-owned storage classes (for the migration provider + runtime attach)."""
    return list(dict.fromkeys(BINANCE_INSTRUMENT_BARS_STORAGE_BY_TRIPLE.values()))


__all__ = [
    "BINANCE_CONNECTORS_STORAGE_APP",
    "BINANCE_INSTRUMENT_BARS_STORAGE_BY_TRIPLE",
    "BinanceInstrumentBars1dUsdmRawStorage",
    "BinanceInstrumentBars1dSpotRawStorage",
    "project_storage_models",
    "storage_for",
]
