"""Return-anchored market-cap time series for the ms-markets ``MarketCap`` signal (ADR 0008).

Historical circulating supply is not available (Binance exposes only a current snapshot via
``src/extractors/market_cap.py``). We already have historical ``close`` and ``volume`` from the Binance
bar DataNodes, so we estimate market cap by **anchoring on the last observed supply per asset and
carrying it back with the daily price returns** — which telescopes to::

    market_cap(t) = S_last * close(t)        (i.e. daily market-cap return == daily price return)

At the anchor (now) this equals the true current market cap; before that it is the return-implied
estimate. ``S_last`` is the last-observed circulating supply per asset, folded in as a **static
per-asset anchor** (not a DataNode). The node's only DataNode dependency is the bar table.

The signal consumes this series by identifier and expects ``market_cap`` / ``price`` / ``volume``
columns keyed by ``(time_index, asset_identifier)``
(``MarketCapConfig.market_cap_time_series``; ``msm_portfolios/contrib/signals/market_cap.py``).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import ClassVar

import pandas as pd
from mainsequence.meta_tables import APIDataNode
from msm.base import MarketsBase
from msm.data_nodes import AssetIndexedDataNode, AssetIndexedDataNodeConfiguration
from msm.settings import ASSET_IDENTIFIER_DIMENSION
from sqlalchemy import DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from ..metatables import BinanceMarketsTimeIndexMetaTableMixin, ProjectStorageNameMixin
from .config import DEFAULT_PORTFOLIO_FREQUENCY_ID, MARKET_CAP_SERIES_IDENTIFIER

# Earliest date to backfill when no incremental watermark exists.
_OFFSET_START = dt.datetime(2017, 1, 1, tzinfo=dt.timezone.utc)


class BinanceMarketCapStorage(
    ProjectStorageNameMixin, BinanceMarketsTimeIndexMetaTableMixin, MarketsBase
):
    """Project-owned storage for the return-anchored market-cap series.

    Keyed ``(time_index, asset_identifier)`` with the three columns the ``MarketCap`` signal reads.
    Uses the project table app via ``BinanceMarketsTimeIndexMetaTableMixin`` (ADR 0008 §6: registered
    through the SDK migration provider).
    """

    __project_storage_concept__: ClassVar[str] = "mktcap"
    __metatable_identifier__: ClassVar[str] = MARKET_CAP_SERIES_IDENTIFIER
    __time_index_name__: ClassVar[str] = "time_index"
    __cadence__: ClassVar[str] = DEFAULT_PORTFOLIO_FREQUENCY_ID
    __index_names__: ClassVar[list[str]] = ["time_index", ASSET_IDENTIFIER_DIMENSION]

    time_index: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={"label": "Time Index", "description": "Bar close time (UTC)."},
    )
    asset_identifier: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={"label": "Asset Identifier", "description": "Universe asset unique_identifier."},
    )
    market_cap: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        info={"label": "Market Cap", "description": "close * last-observed circulating supply."},
    )
    price: Mapped[float | None] = mapped_column(
        Float, nullable=True, info={"label": "Price", "description": "Bar close."}
    )
    volume: Mapped[float | None] = mapped_column(
        Float, nullable=True, info={"label": "Volume", "description": "Bar base-asset volume."}
    )


class BinanceMarketCap(AssetIndexedDataNode):
    """DataNode that publishes ``market_cap = close * S_last`` (+ ``price``, ``volume``) per asset.

    Parameters
    ----------
    bars_table_uid:
        Registered MetaTable uid of the Binance bar storage to source ``close``/``volume`` from
        (wrapped with ``APIDataNode.build_from_table_uid`` and declared as the only DataNode dependency,
        mirroring ms-markets ``InterpolatedPrices``).
    asset_identifiers:
        The portfolio universe — asset ``unique_identifier`` values (the bar/category members).
    supply_map:
        ``asset_identifier -> last-observed circulating supply`` (``S_last``); a static anchor.
    """

    def __init__(
        self,
        *,
        bars_table_uid: str,
        asset_identifiers: Sequence[str],
        supply_map: Mapping[str, float],
        namespace: str | None = None,
    ) -> None:
        self._bars_table_uid = str(bars_table_uid)
        self._asset_identifiers = [str(a) for a in asset_identifiers]
        self._supply_map = {str(k): float(v) for k, v in supply_map.items()}
        # The price/return source. Declared as a dependency so the platform updates it first.
        self.bars_ts = APIDataNode.build_from_table_uid(self._bars_table_uid)
        super().__init__(
            config=AssetIndexedDataNodeConfiguration(asset_list=self._asset_identifiers),
            storage_table=BinanceMarketCapStorage,
            hash_namespace=namespace,
        )

    @classmethod
    def _required_storage_table(cls) -> type[BinanceMarketCapStorage]:
        return BinanceMarketCapStorage

    def get_asset_list(self) -> list[str]:
        return list(self._asset_identifiers)

    def dependencies(self) -> dict[str, APIDataNode]:
        return {"bars_ts": self.bars_ts}

    def update(self) -> pd.DataFrame:
        """Read bar close/volume, multiply close by the per-asset supply anchor, emit the series.

        Both the bar table and this series key on the ms-markets ``asset_identifier`` dimension, so no
        re-key is needed. The incremental watermark helpers (``update_statistics`` / range maps) are the
        ms-markets idiom; for the first backfill a full read from ``_OFFSET_START`` is used.
        """

        bars = self.bars_ts.get_df_between_dates(
            start_date=_OFFSET_START,
            great_or_equal=True,
        )
        if bars is None or bars.empty:
            return pd.DataFrame()

        # bars index: (time_index, asset_identifier) — same dimension this series uses.
        asset_level = bars.index.get_level_values(ASSET_IDENTIFIER_DIMENSION)

        out = pd.DataFrame(index=bars.index)
        out["price"] = bars["close"].to_numpy()
        out["volume"] = bars["volume"].to_numpy()
        supply = asset_level.map(self._supply_map)
        out["market_cap"] = bars["close"].to_numpy() * supply.to_numpy(dtype="float64")
        out = out.dropna(subset=["market_cap"])  # assets with no known supply are skipped
        return out[["market_cap", "price", "volume"]]


__all__ = ["BinanceMarketCap", "BinanceMarketCapStorage"]
