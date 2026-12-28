"""Canonical public Binance USD-M perpetual funding observations."""

from __future__ import annotations

import datetime as dt
from typing import ClassVar

from msm.settings import ASSET_IDENTIFIER_DIMENSION
from sqlalchemy import DateTime, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from binance_connectors.base import ProjectBase
from binance_connectors.market_data.storage import _ASSET_IDENTIFIER_FK
from binance_connectors.metatables import (
    BinanceMarketsTimeIndexMetaTableMixin,
    ProjectStorageNameMixin,
)


class BinancePerpetualFundingRateStorage(
    ProjectStorageNameMixin,
    BinanceMarketsTimeIndexMetaTableMixin,
    ProjectBase,
):
    """Observed funding events keyed by their canonical Future Asset.

    ``source_event_identifier`` distinguishes Binance Regular and Special
    funding rows that can share one contract and economic timestamp.
    ``source_revision`` is part of the storage grain so the upstream portfolio
    ledger can identify an immutable source revision explicitly.
    """

    __project_storage_concept__: ClassVar[str] = "perpetual_funding_rate"
    __markets_base_identifier__: ClassVar[str] = "BinancePerpetualFundingRateTSV2"
    __metatable_description__ = (
        "Observed Binance USD-M perpetual funding events keyed by registered Future Asset, "
        "provider event identity, and immutable source revision."
    )
    __time_index_name__: ClassVar[str] = "time_index"
    __index_names__: ClassVar[list[str]] = [
        "time_index",
        ASSET_IDENTIFIER_DIMENSION,
        "source_event_identifier",
        "source_revision",
    ]

    time_index: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={
            "label": "Funding Time",
            "description": "UTC economic timestamp at which Binance charged the funding event.",
        },
    )
    asset_identifier: Mapped[str] = mapped_column(
        String(255),
        ForeignKey(_ASSET_IDENTIFIER_FK, ondelete="RESTRICT"),
        nullable=False,
        info={
            "label": "Future Asset",
            "description": "Canonical registered Binance USD-M perpetual Future identifier.",
        },
    )
    source_event_identifier: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={
            "label": "Source Event",
            "description": "Stable Binance funding event identity.",
        },
    )
    source_revision: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        info={
            "label": "Source Revision",
            "description": "SHA-256 revision of the canonical Binance event payload.",
        },
    )
    observed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={
            "label": "Observed At",
            "description": (
                "As-known availability timestamp. Binance funding outcomes are treated as "
                "available at their settlement timestamp."
            ),
        },
    )
    funding_rate: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        info={
            "label": "Funding Rate",
            "description": "Finite signed funding rate reported by Binance.",
        },
    )
    mark_price: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        info={
            "label": "Funding Mark",
            "description": "Strictly positive mark price associated with the funding charge.",
        },
    )
    rate_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={
            "label": "Rate Type",
            "description": "Binance funding-rate classification, such as Regular or Special.",
        },
    )


__all__ = ["BinancePerpetualFundingRateStorage"]
