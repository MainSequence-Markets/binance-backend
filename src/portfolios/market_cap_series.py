"""Return-anchored market-cap time series for the ms-markets ``MarketCap`` signal (ADR 0008).

Historical circulating supply is not available (Binance exposes only a current snapshot via
``src/extractors/market_cap.py``). We already have historical ``close`` and ``volume`` from the Binance
bar DataNodes, so we estimate market cap by **anchoring on the last observed supply per asset and
carrying it back with the daily price returns** — which telescopes to::

    market_cap(t) = S_last * close(t)        (i.e. daily market-cap return == daily price return)

At the anchor (now) this equals the true current market cap; before that it is the return-implied
estimate. ``S_last`` is the last-observed circulating supply per asset, folded in as a **static
per-asset anchor** (not a DataNode). The node's only DataNode dependency is the bar source.

The project portfolio graph should pass the same source bars DataNode object used by
``InterpolatedPrices`` into this node. The UID-based source path remains for compatibility.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import ClassVar

import pandas as pd
from msm.base import MarketsBase
from msm.data_nodes import AssetIndexedDataNode, AssetIndexedDataNodeConfiguration
from msm.models import AssetTable
from msm.settings import ASSET_IDENTIFIER_DIMENSION
from sqlalchemy import DateTime, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from mainsequence.meta_tables import TimeIndexTableRef, TimeIndexTableUpdater

from ..assets.binance_spot import build_currency_unique_identifier
from ..metatables import BinanceMarketsTimeIndexMetaTableMixin, ProjectStorageNameMixin
from .config import DEFAULT_PORTFOLIO_FREQUENCY_ID, MARKET_CAP_SERIES_IDENTIFIER

# Earliest date to backfill when no incremental watermark exists.
_OFFSET_START = dt.datetime(2017, 1, 1, tzinfo=dt.timezone.utc)
_TIME_INDEX_NAME = "time_index"


def binance_market_cap_asset_identifier(asset_identifier: str) -> str:
    """Return the Binance currency asset identifier used for market-cap rows.

    Market cap is a property of the base currency asset (``BTC__BINANCE``), not of a
    tradable instrument such as ``BTC/USDT__BINANCE`` or ``BTC/USDT__BINANCE_FUTURES``.
    This is intentionally aligned with spot account holdings identity.
    """

    value = str(asset_identifier).strip().upper()
    if not value:
        raise ValueError("asset_identifier must be non-empty.")

    base = value.split("__", 1)[0].split("/", 1)[0]
    if not base:
        raise ValueError(
            f"Cannot derive market-cap asset identifier from {asset_identifier!r}."
        )
    return build_currency_unique_identifier(base)


def _scope_field(asset: object, field_name: str) -> object | None:
    if isinstance(asset, Mapping):
        return asset.get(field_name)
    return getattr(asset, field_name, None)


def _source_asset_identifier(asset: object) -> str:
    if isinstance(asset, str):
        return asset

    value = (
        _scope_field(asset, ASSET_IDENTIFIER_DIMENSION)
        or _scope_field(asset, "asset_identifier")
        or _scope_field(asset, "unique_identifier")
    )
    if not isinstance(value, str) or not value.strip():
        raise TypeError(
            "BinanceMarketCap asset scope items must be strings or expose "
            f"{ASSET_IDENTIFIER_DIMENSION!r}/'asset_identifier'."
        )
    return value


def _market_cap_reference_identifier(asset: object) -> str:
    if isinstance(asset, str):
        return binance_market_cap_asset_identifier(asset)

    value = (
        _scope_field(asset, "spot_reference_asset_unique_identifier")
        or _scope_field(asset, "base_asset_unique_identifier")
        or _scope_field(asset, "spot_reference_unique_identifier")
    )
    if not isinstance(value, str) or not value.strip():
        raise TypeError(
            "BinanceMarketCap asset scope items must expose a market-cap base "
            "asset reference."
        )
    return value


def _ensure_time_index_utc_ns(index: pd.Index) -> pd.Index:
    if isinstance(index, pd.MultiIndex):
        if _TIME_INDEX_NAME not in index.names:
            return index
        arrays = []
        for name in index.names:
            values = index.get_level_values(name)
            if name == _TIME_INDEX_NAME:
                values = pd.DatetimeIndex(
                    pd.to_datetime(values, utc=True).astype("datetime64[ns, UTC]"),
                    name=name,
                )
            arrays.append(values)
        return pd.MultiIndex.from_arrays(arrays, names=index.names)

    if index.name != _TIME_INDEX_NAME:
        return index

    return pd.DatetimeIndex(
        pd.to_datetime(index, utc=True).astype("datetime64[ns, UTC]"),
        name=index.name,
    )


def _date_range_operand(last_update: dt.datetime | None) -> str:
    return ">=" if last_update is None else ">"


class BinanceMarketCapStorage(
    ProjectStorageNameMixin, BinanceMarketsTimeIndexMetaTableMixin, MarketsBase
):
    """Project-owned storage for the return-anchored market-cap series.

    Keyed ``(time_index, asset_identifier)`` where ``asset_identifier`` is the market-cap currency
    asset, for example ``BTC__BINANCE``. Uses the project table app via
    ``BinanceMarketsTimeIndexMetaTableMixin`` (ADR 0008 §6: registered through the SDK migration
    provider).
    """

    __project_storage_concept__: ClassVar[str] = "mktcap"
    __markets_base_identifier__: ClassVar[str] = MARKET_CAP_SERIES_IDENTIFIER
    __metatable_description__ = (
        "Daily Binance asset market-cap estimates derived from closing prices and the latest "
        "available circulating-supply observations."
    )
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
        ForeignKey(
            f"{AssetTable.__table__.fullname}.unique_identifier",
            ondelete="RESTRICT",
        ),
        nullable=False,
        info={
            "label": "Asset Identifier",
            "description": "Market-cap currency asset unique_identifier, e.g. BTC__BINANCE.",
        },
    )
    market_cap: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        info={
            "label": "Market Cap",
            "description": "close * last-observed circulating supply.",
        },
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
        Backward-compatible source path. Registered MetaTable uid of the Binance bar storage to source
        ``close``/``volume`` from, wrapped with ``TimeIndexTableRef.from_uid``.
    source_price_instance:
        Preferred source path for portfolio workflows. Pass the already-built Binance bars DataNode or
        TimeIndexTableRef so both the interpolated-price branch and market-cap branch share the same source
        object in the dependency graph.
    asset_identifiers:
        The source price universe. Items may be plain tradable asset identifiers or binding objects
        that expose ``asset_identifier`` plus ``spot_reference_asset_unique_identifier`` /
        ``base_asset_unique_identifier``. Binding objects let the node use registered base/quote asset
        properties instead of deriving the market-cap asset by string convention.
    supply_map:
        ``market-cap asset identifier -> last-observed circulating supply`` (``S_last``), for example
        ``BTC__BINANCE -> 19_000_000``. This is a static anchor.
    """

    def __init__(
        self,
        *,
        bars_table_uid: str | None = None,
        source_price_instance: TimeIndexTableUpdater | TimeIndexTableRef | None = None,
        asset_identifiers: Sequence[object],
        supply_map: Mapping[str, float],
        namespace: str | None = None,
    ) -> None:
        self.bars_ts, self._bars_table_uid = self._resolve_bars_source(
            bars_table_uid=bars_table_uid,
            source_price_instance=source_price_instance,
        )
        self._supply_map = {str(k): float(v) for k, v in supply_map.items()}
        source_asset_items = list(asset_identifiers)
        self._source_asset_items = source_asset_items
        self._source_asset_identifiers = [
            _source_asset_identifier(asset) for asset in source_asset_items
        ]
        self._asset_identifiers = self._derive_market_cap_asset_identifiers(source_asset_items)
        super().__init__(
            config=AssetIndexedDataNodeConfiguration(asset_list=self._asset_identifiers),
            output_table=BinanceMarketCapStorage,
            hash_namespace=namespace,
        )

    @staticmethod
    def _resolve_bars_source(
        *,
        bars_table_uid: str | None,
        source_price_instance: TimeIndexTableUpdater | TimeIndexTableRef | None,
    ) -> tuple[TimeIndexTableUpdater | TimeIndexTableRef, str | None]:
        has_uid = bars_table_uid not in (None, "")
        has_instance = source_price_instance is not None
        if has_uid == has_instance:
            raise ValueError(
                "BinanceMarketCap requires exactly one price source: "
                "bars_table_uid or source_price_instance."
            )

        if source_price_instance is not None:
            return source_price_instance, None

        source_uid = str(bars_table_uid)
        return TimeIndexTableRef.from_uid(source_uid), source_uid

    @classmethod
    def _required_output_table(cls) -> type[BinanceMarketCapStorage]:
        return BinanceMarketCapStorage

    def get_asset_list(self) -> list[str]:
        return list(self._asset_identifiers)

    @staticmethod
    def _derive_market_cap_asset_identifiers(
        source_asset_identifiers: Sequence[object],
    ) -> list[str]:
        return sorted(
            {
                _market_cap_reference_identifier(asset_identifier)
                for asset_identifier in source_asset_identifiers
            }
        )

    def dependencies(self) -> dict[str, TimeIndexTableUpdater | TimeIndexTableRef]:
        return {"bars_ts": self.bars_ts}

    def _market_cap_asset_identifier(self, source_asset_identifier: str) -> str:
        for asset in getattr(self, "_source_asset_items", []):
            if _source_asset_identifier(asset) == source_asset_identifier:
                return _market_cap_reference_identifier(asset)
        return binance_market_cap_asset_identifier(source_asset_identifier)

    def _source_bar_dimension_range_map(self) -> list[dict[str, object]]:
        range_map: list[dict[str, object]] = []
        for asset in self._source_asset_items:
            source_asset_identifier = _source_asset_identifier(asset)
            market_cap_asset_identifier = _market_cap_reference_identifier(asset)
            last_update = self.update_statistics.get_last_update_for_identity(
                market_cap_asset_identifier
            )
            range_map.append(
                {
                    "coordinate": {
                        ASSET_IDENTIFIER_DIMENSION: source_asset_identifier,
                    },
                    "start_date": last_update or _OFFSET_START,
                    "start_date_operand": _date_range_operand(last_update),
                }
            )
        return range_map

    def update(self) -> pd.DataFrame:
        """Read bar close/volume, multiply close by the per-asset supply anchor, emit the series.

        The bar table is keyed by tradable source instruments, while this series is keyed by market-cap
        currency assets such as ``BTC__BINANCE``. Incremental ranges are computed from the last
        market-cap row per output asset and translated back to the corresponding source bar asset.
        First-run assets backfill from ``_OFFSET_START``.
        """

        bars = self.bars_ts.get_df_between_dates(
            dimension_range_map=self._source_bar_dimension_range_map(),
        )
        if bars is None or bars.empty:
            return pd.DataFrame()

        # bars index: (time_index, asset_identifier), where asset_identifier is a tradable source
        # instrument. Market-cap output must be keyed by the base currency asset instead.
        source_asset_level = bars.index.get_level_values(ASSET_IDENTIFIER_DIMENSION).map(str)
        market_cap_asset_level = source_asset_level.map(self._market_cap_asset_identifier)

        out = pd.DataFrame(index=bars.index)
        out["price"] = bars["close"].to_numpy()
        out["volume"] = bars["volume"].to_numpy()
        supply = market_cap_asset_level.map(self._supply_map)
        out["market_cap"] = (
            bars["close"].to_numpy() * supply.to_numpy(dtype="float64")
        )
        out = out.dropna(subset=["market_cap"])  # assets with no known supply are skipped
        out.index = _ensure_time_index_utc_ns(out.index)
        index_names = list(out.index.names)
        out = out.reset_index()
        out[ASSET_IDENTIFIER_DIMENSION] = out[ASSET_IDENTIFIER_DIMENSION].map(
            self._market_cap_asset_identifier
        )
        out = out.set_index(index_names).sort_index()
        return out[["market_cap", "price", "volume"]]


__all__ = [
    "BinanceMarketCap",
    "BinanceMarketCapStorage",
    "binance_market_cap_asset_identifier",
]
