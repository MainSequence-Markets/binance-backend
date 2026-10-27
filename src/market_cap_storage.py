"""The project's single market-cap TimeIndexMetaTable contract."""

from __future__ import annotations

import datetime as dt
from typing import ClassVar

from msm.base import MarketsBase
from msm.models import AssetTable
from msm.settings import ASSET_IDENTIFIER_DIMENSION
from sqlalchemy import DateTime, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from src.metatable_mixins import BinanceMarketsTimeIndexMetaTableMixin, ProjectStorageNameMixin


class BaseCurrencyMarketCapStorage(
    ProjectStorageNameMixin,
    BinanceMarketsTimeIndexMetaTableMixin,
    MarketsBase,
):
    """Canonical daily market-cap observations keyed by base-currency Assets.

    The existing physical/logical identity is intentionally retained so the Universe
    workflow reuses the project's original market-cap table instead of registering a
    second table. ``price`` and ``volume`` are legacy nullable columns; canonical
    CoinLore observations populate only ``market_cap``.
    """

    __project_storage_concept__: ClassVar[str] = "mktcap"
    __markets_base_identifier__: ClassVar[str] = "BinanceMarketCapTS"
    __metatable_description__ = (
        "Daily provider-neutral market-cap observations keyed by registered base-currency "
        "Assets. The nullable price and volume columns are retained for compatibility with "
        "the original table contract."
    )
    __time_index_name__: ClassVar[str] = "time_index"
    __cadence__: ClassVar[str] = "1d"
    __index_names__: ClassVar[list[str]] = ["time_index", ASSET_IDENTIFIER_DIMENSION]

    time_index: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={"label": "Time Index", "description": "UTC observation timestamp."},
    )
    asset_identifier: Mapped[str] = mapped_column(
        String(255),
        ForeignKey(
            f"{AssetTable.__table__.fullname}.unique_identifier",
            ondelete="RESTRICT",
        ),
        nullable=False,
        info={
            "label": "Asset Identifier",
            "description": "Registered base-currency Asset identifier, such as BTC__BINANCE.",
        },
    )
    market_cap: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        info={
            "label": "Market Cap",
            "description": "Current market capitalization denominated in USD.",
        },
    )
    price: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        info={
            "label": "Price",
            "description": "Legacy optional reference price; canonical observations leave it null.",
        },
    )
    volume: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        info={
            "label": "Volume",
            "description": "Legacy optional volume; canonical observations leave it null.",
        },
    )


__all__ = ["BaseCurrencyMarketCapStorage"]
