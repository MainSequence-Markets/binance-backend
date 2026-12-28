"""Binance bar request, normalization, and asset-binding helpers."""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from binance_connectors.settings import FAMILY

UTC = dt.timezone.utc
NEW_YORK = UTC
SUPPORTED_BINANCE_BAR_FREQUENCIES = (
    "1m",
    "5m",
    "15m",
    "30m",
    "1h",
    "1d",
)
SUPPORTED_BINANCE_DATA_FEEDS = (FAMILY,)
SUPPORTED_BINANCE_ADJUSTMENTS = ("raw",)
DEFAULT_BAR_SYMBOL_BATCH_SIZE = 200
BINANCE_ASSET_IDENTIFIER_PREFIX = "BINANCE::"


@dataclass(frozen=True)
class AssetTickerFigi:
    """Lightweight asset-resolution record fed to the symbol binder.

    Replaces the old SDK ``Asset`` object. The ticker comes from required
    ``BinanceAssetDetails``; FIGI is optional reference metadata only. The canonical
    ``unique_identifier`` is the Binance-UUID-backed identity used in storage.
    """

    unique_identifier: str
    ticker: str | None = None
    figi: str | None = None


@dataclass(frozen=True)
class BinanceBarAssetBinding:
    asset: Any
    unique_identifier: str
    binance_symbol: str


def normalize_frequency_id(frequency_id: str) -> str:
    normalized_frequency = frequency_id.strip().lower()
    aliases = {
        "1min": "1m",
        "1mins": "1m",
        "5min": "5m",
        "5mins": "5m",
        "15min": "15m",
        "15mins": "15m",
        "30min": "30m",
        "30mins": "30m",
        "60m": "1h",
        "1hr": "1h",
        "1hour": "1h",
        "1day": "1d",
        "1days": "1d",
    }
    normalized_frequency = aliases.get(normalized_frequency, normalized_frequency)
    if normalized_frequency not in SUPPORTED_BINANCE_BAR_FREQUENCIES:
        raise ValueError(
            f"Unsupported Binance bar frequency {frequency_id!r}. Supported values: "
            f"{', '.join(SUPPORTED_BINANCE_BAR_FREQUENCIES)}."
        )
    return normalized_frequency


def frequency_id_to_timedelta(frequency_id: str) -> dt.timedelta:
    normalized_frequency = normalize_frequency_id(frequency_id)
    mapping = {
        "1m": dt.timedelta(minutes=1),
        "5m": dt.timedelta(minutes=5),
        "15m": dt.timedelta(minutes=15),
        "30m": dt.timedelta(minutes=30),
        "1h": dt.timedelta(hours=1),
        "1d": dt.timedelta(days=1),
    }
    return mapping[normalized_frequency]


def normalize_feed(feed: str) -> str:
    normalized_feed = feed.strip().lower()
    if normalized_feed not in SUPPORTED_BINANCE_DATA_FEEDS:
        raise ValueError(
            f"Unsupported Binance data feed {feed!r}. Supported values: "
            f"{', '.join(SUPPORTED_BINANCE_DATA_FEEDS)}."
        )
    return normalized_feed


def normalize_adjustment(adjustment: str) -> str:
    normalized_adjustment = adjustment.strip().lower()
    if normalized_adjustment not in SUPPORTED_BINANCE_ADJUSTMENTS:
        raise ValueError(
            f"Unsupported Binance adjustment {adjustment!r}. Supported values: "
            f"{', '.join(SUPPORTED_BINANCE_ADJUSTMENTS)}."
        )
    return normalized_adjustment


def current_period_start(now_utc: dt.datetime, frequency_id: str) -> dt.datetime:
    normalized_frequency = normalize_frequency_id(frequency_id)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=UTC)
    else:
        now_utc = now_utc.astimezone(UTC)

    if normalized_frequency == "1d":
        return now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    if normalized_frequency == "1h":
        return now_utc.replace(minute=0, second=0, microsecond=0)

    minutes = {
        "1m": 1,
        "5m": 5,
        "15m": 15,
        "30m": 30,
    }[normalized_frequency]
    floored_minute = (now_utc.minute // minutes) * minutes
    return now_utc.replace(minute=floored_minute, second=0, microsecond=0)


def _is_canonical_binance_asset_identifier(unique_identifier: str) -> bool:
    if not unique_identifier.startswith(BINANCE_ASSET_IDENTIFIER_PREFIX):
        return False
    provider_uid = unique_identifier.removeprefix(BINANCE_ASSET_IDENTIFIER_PREFIX)
    try:
        uuid.UUID(provider_uid)
    except ValueError:
        return False
    return True


def resolve_asset_bindings_from_category_assets(
    *,
    assets: Sequence[Any],
    trading_client=None,
) -> list[BinanceBarAssetBinding]:
    bindings = []
    unresolved_assets = []
    for asset in assets:
        if (
            not asset.ticker
            or ":" in asset.ticker
            or not _is_canonical_binance_asset_identifier(str(asset.unique_identifier))
        ):
            unresolved_assets.append(asset)
            continue
        bindings.append(
            BinanceBarAssetBinding(
                asset=asset,
                unique_identifier=asset.unique_identifier,
                binance_symbol=asset.ticker.upper(),
            )
        )

    if unresolved_assets:
        raise ValueError(
            "These category assets could not be resolved to Binance symbols: "
            f"{sorted(asset.unique_identifier for asset in unresolved_assets)!r}"
        )

    return bindings


def fetch_instrument_bars_frame(
    *, client, symbol_batch, frequency_id, start, end, feed, adjustment
):
    normalize_feed(feed)
    normalize_adjustment(adjustment)
    interval = normalize_frequency_id(frequency_id)
    stop = int(end.timestamp() * 1000)
    output = []
    from . import archive

    def rest_pages(symbol, cursor):
        while cursor < stop:
            rows = client.public(
                "/klines",
                symbol=symbol,
                interval=interval,
                startTime=cursor,
                endTime=stop - 1,
                limit=1000,
            )
            if not rows:
                break
            yield rows
            next_cursor = int(rows[-1][6]) + 1
            if next_cursor <= cursor:
                raise ValueError("Non-advancing Binance kline page.")
            cursor = next_cursor
            if len(rows) < 1000:
                break

    for symbol in symbol_batch:
        cursor = int(start.timestamp() * 1000)
        pages = (
            archive.daily_pages(client, symbol=symbol, start=cursor, stop=stop)
            if interval == "1d" and archive.enabled()
            else rest_pages(symbol, cursor)
        )
        for rows in pages:
            for row in rows:
                if int(row[6]) >= stop or int(row[0]) < cursor:
                    continue
                volume = float(row[5])
                output.append(
                    dict(
                        timestamp=pd.Timestamp(row[0], unit="ms", tz="UTC"),
                        symbol=symbol,
                        open=row[1],
                        high=row[2],
                        low=row[3],
                        close=row[4],
                        volume=volume,
                        trade_count=row[8],
                        vwap=float(row[7]) / volume if volume else None,
                    )
                )
    return pd.DataFrame(output)


def stock_sessions(first, last):
    return {
        day.date(): (day.to_pydatetime(), day.to_pydatetime() + dt.timedelta(days=1))
        for day in pd.date_range(first, last, tz="UTC")
    }


def normalize_instrument_bars_frame(
    *,
    frame: pd.DataFrame,
    frequency_id: str,
    asset_identifier_by_symbol: dict[str, str],
    last_update_by_asset_identifier: dict[str, dt.datetime],
    period_cutoff: dt.datetime,
) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame()

    normalized = frame.reset_index().rename(columns={"timestamp": "bar_start_time"})
    normalized["symbol"] = normalized["symbol"].astype(str).str.upper()
    normalized["bar_start_time"] = pd.to_datetime(normalized["bar_start_time"], utc=True).astype(
        "datetime64[ns, UTC]"
    )
    normalized["open_time"] = normalized["bar_start_time"]
    normalized["time_index"] = normalized["open_time"] + pd.Timedelta(
        frequency_id_to_timedelta(frequency_id)
    )
    normalized = normalized[normalized["time_index"] <= period_cutoff]
    normalized["asset_identifier"] = normalized["symbol"].map(asset_identifier_by_symbol)
    normalized = normalized[normalized["asset_identifier"].notna()].copy()
    normalized = normalized[normalized["bar_start_time"] < period_cutoff].copy()
    if normalized.empty:
        return pd.DataFrame()

    normalized["last_update"] = normalized["asset_identifier"].map(last_update_by_asset_identifier)
    normalized = normalized[normalized["time_index"] > normalized["last_update"]].copy()
    if normalized.empty:
        return pd.DataFrame()

    for column_name in ("open", "high", "low", "close", "volume", "trade_count", "vwap"):
        if column_name not in normalized.columns:
            normalized[column_name] = pd.NA

    normalized = normalized[
        [
            "time_index",
            "asset_identifier",
            "open_time",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "trade_count",
            "vwap",
        ]
    ].copy()
    for column_name in ("open", "high", "low", "close", "volume", "trade_count", "vwap"):
        # MetaTables enforces Float columns even when a whole batch contains only integers.
        normalized[column_name] = pd.to_numeric(normalized[column_name], errors="coerce").astype(
            "float64"
        )

    normalized = normalized.drop_duplicates(
        subset=["time_index", "asset_identifier"],
        keep="last",
    )
    normalized = normalized.sort_values(["time_index", "asset_identifier"])
    normalized = normalized.set_index(["time_index", "asset_identifier"])
    normalized.index = normalized.index.set_names(["time_index", "asset_identifier"])
    normalized.index = pd.MultiIndex.from_arrays(
        [
            normalized.index.get_level_values("time_index").astype("datetime64[ns, UTC]"),
            normalized.index.get_level_values("asset_identifier"),
        ],
        names=["time_index", "asset_identifier"],
    )
    return normalized


def group_bindings_by_last_update(
    *,
    bindings: Sequence[BinanceBarAssetBinding],
    last_update_by_asset_identifier: dict[str, dt.datetime],
) -> dict[dt.datetime, list[BinanceBarAssetBinding]]:
    """Bucket bindings by their shared per-asset last-update timestamp.

    Each bucket is fetched with a single Binance ``request_start``, preserving the legacy
    batching. The ``last_update_by_asset_identifier`` map is now derived from
    ``AssetIndexedUpdater.get_asset_update_range_map_great_or_equal()`` instead of the removed
    ``UpdateStatistics.get_last_update_index_2d``.
    """
    grouped_bindings: dict[dt.datetime, list[BinanceBarAssetBinding]] = defaultdict(list)
    for binding in bindings:
        grouped_bindings[last_update_by_asset_identifier[binding.unique_identifier]].append(binding)
    return dict(sorted(grouped_bindings.items(), key=lambda item: item[0]))
