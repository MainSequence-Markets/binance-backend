from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass

import pandas as pd

from .settings import (
    BINANCE_RAW_FILE_SPOT_DATA_PATH_ENV,
    BINANCE_RAW_FILE_USDM_DATA_PATH_ENV,
    BINANCE_VISION_BASE_URL,
    BINANCE_VISION_SPOT_DATA_PATH,
    BINANCE_VISION_USDM_DATA_PATH,
)

UTC = dt.timezone.utc
SPOT_SOURCE_KIND = "spot"
USDM_PERPETUAL_SOURCE_KIND = "usdm_perpetual"


@dataclass(frozen=True)
class TradeProcessingChunk:
    date: pd.Timestamp
    is_daily: bool


@dataclass(frozen=True)
class BinanceRawLocation:
    relative_path: str
    primary_url: str
    csv_filename: str
    mirror_relative_paths: tuple[str, ...] = ()


def normalize_binance_symbol_input(raw_symbol: str) -> str:
    normalized = raw_symbol.strip().upper().replace("/", "")
    if not normalized:
        raise ValueError("Binance symbol must not be empty.")
    return normalized


def normalize_frequency_id(frequency_id: str) -> str:
    normalized = frequency_id.strip().lower()
    aliases = {
        "1min": "1m",
        "5min": "5m",
        "15min": "15m",
        "30min": "30m",
        "60min": "1h",
        "1hour": "1h",
        "4hour": "4h",
        "1day": "1d",
        "1days": "1d",
        "1week": "1w",
    }
    return aliases.get(normalized, normalized)


def parse_frequency_seconds(frequency_id: str) -> int:
    normalized = normalize_frequency_id(frequency_id)
    suffix = normalized[-1]
    magnitude = int(normalized[:-1])
    multiplier = {
        "s": 1,
        "m": 60,
        "h": 60 * 60,
        "d": 60 * 60 * 24,
        "w": 60 * 60 * 24 * 7,
    }.get(suffix)
    if multiplier is None:
        raise ValueError(f"Unsupported Binance bar frequency: {frequency_id!r}")
    return magnitude * multiplier


def as_utc_timestamp(value: dt.datetime | pd.Timestamp) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        return timestamp.tz_localize(UTC)
    return timestamp.tz_convert(UTC)


def first_of_month(ts: pd.Timestamp) -> pd.Timestamp:
    return ts.replace(day=1)


def build_daily_date_range(
    *,
    start_date: dt.date | dt.datetime | pd.Timestamp,
    end_date: dt.date | dt.datetime | pd.Timestamp,
) -> pd.DatetimeIndex:
    start = as_utc_timestamp(pd.Timestamp(start_date).normalize())
    end = as_utc_timestamp(pd.Timestamp(end_date).normalize())
    if end < start:
        raise ValueError("end_date must be on or after start_date")
    return pd.date_range(start=start, end=end, freq="D", tz=UTC)


def trade_processing_chunks(
    date_range: pd.DatetimeIndex,
    *,
    limit_update_time: dt.datetime | None,
) -> list[TradeProcessingChunk]:
    processing_chunks: list[TradeProcessingChunk] = []
    processed_months: set[tuple[int, int]] = set()
    limit_for_check = (
        as_utc_timestamp(limit_update_time).date()
        if limit_update_time is not None
        else dt.datetime.now(UTC).date()
    )

    for ts in date_range:
        is_daily = (limit_for_check - ts.date()).days <= 33
        if is_daily:
            processing_chunks.append(TradeProcessingChunk(date=ts, is_daily=True))
            continue

        key = (ts.year, ts.month)
        if key not in processed_months:
            processing_chunks.append(TradeProcessingChunk(date=first_of_month(ts), is_daily=False))
            processed_months.add(key)
    return processing_chunks


def kline_processing_chunks(date_range: pd.DatetimeIndex, frequency_id: str) -> list[pd.Timestamp]:
    if normalize_frequency_id(frequency_id) != "1d":
        return list(date_range)

    month_starts: dict[tuple[int, int], pd.Timestamp] = {}
    for ts in date_range:
        key = (ts.year, ts.month)
        month_starts.setdefault(key, first_of_month(ts))
    return list(month_starts.values())


def dedupe_paths(paths: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(path.strip("/") for path in paths if path.strip("/")))


def raw_data_path(env_name: str, default: str) -> str:
    raw_value = os.environ.get(env_name)
    if raw_value is None or raw_value.strip() == "":
        return default
    return raw_value.strip().strip("/")


def canonical_data_path(source_kind: str) -> str:
    return (
        BINANCE_VISION_SPOT_DATA_PATH
        if source_kind == SPOT_SOURCE_KIND
        else BINANCE_VISION_USDM_DATA_PATH
    )


def configured_mirror_data_path(source_kind: str) -> str:
    if source_kind == SPOT_SOURCE_KIND:
        return raw_data_path(BINANCE_RAW_FILE_SPOT_DATA_PATH_ENV, BINANCE_VISION_SPOT_DATA_PATH)
    return raw_data_path(BINANCE_RAW_FILE_USDM_DATA_PATH_ENV, BINANCE_VISION_USDM_DATA_PATH)


def mirror_data_path(source_kind: str) -> str:
    configured_path = configured_mirror_data_path(source_kind)
    if source_kind != USDM_PERPETUAL_SOURCE_KIND:
        return configured_path
    if configured_path.endswith("/um"):
        return configured_path
    return f"{configured_path}/um"


def legacy_flat_mirror_data_path(source_kind: str) -> str:
    configured_path = configured_mirror_data_path(source_kind)
    if source_kind != USDM_PERPETUAL_SOURCE_KIND:
        return configured_path
    if configured_path.endswith("/um"):
        return configured_path.rsplit("/um", 1)[0]
    return configured_path


def trade_relative_location(
    *,
    source_kind: str,
    binance_symbol: str,
    chunk: TradeProcessingChunk,
) -> BinanceRawLocation:
    symbol = normalize_binance_symbol_input(binance_symbol)
    canonical_root = canonical_data_path(source_kind)
    mirror_root = mirror_data_path(source_kind)
    folder = "daily" if chunk.is_daily else "monthly"
    date_token = chunk.date.strftime("%Y-%m-%d" if chunk.is_daily else "%Y-%m")
    filename = f"{symbol}-trades-{date_token}.zip"
    relative_path = f"{canonical_root}/{folder}/trades/{symbol}/{filename}"
    return BinanceRawLocation(
        relative_path=relative_path,
        primary_url=f"{BINANCE_VISION_BASE_URL}/{relative_path}",
        csv_filename=filename.replace(".zip", ".csv"),
        mirror_relative_paths=dedupe_paths(
            [
                f"{mirror_root}/{folder}/trades/{symbol}/{filename}",
                relative_path,
            ]
        ),
    )


def kline_relative_location(
    *,
    source_kind: str,
    binance_symbol: str,
    frequency_id: str,
    chunk_date: pd.Timestamp,
) -> BinanceRawLocation:
    symbol = normalize_binance_symbol_input(binance_symbol)
    normalized_frequency = normalize_frequency_id(frequency_id)
    is_daily = normalized_frequency != "1d"
    canonical_root = canonical_data_path(source_kind)
    mirror_root = mirror_data_path(source_kind)
    folder = "daily" if is_daily else "monthly"
    date_token = chunk_date.strftime("%Y-%m-%d" if is_daily else "%Y-%m")
    filename = f"{symbol}-{normalized_frequency}-{date_token}.zip"
    relative_path = (
        f"{canonical_root}/{folder}/klines/{symbol}/{normalized_frequency}/{filename}"
    )
    return BinanceRawLocation(
        relative_path=relative_path,
        primary_url=f"{BINANCE_VISION_BASE_URL}/{relative_path}",
        csv_filename=filename.replace(".zip", ".csv"),
        mirror_relative_paths=dedupe_paths(
            [
                f"{mirror_root}/{folder}/klines/{symbol}/{normalized_frequency}/{filename}",
                relative_path,
            ]
        ),
    )


__all__ = [
    "BinanceRawLocation",
    "SPOT_SOURCE_KIND",
    "TradeProcessingChunk",
    "USDM_PERPETUAL_SOURCE_KIND",
    "as_utc_timestamp",
    "build_daily_date_range",
    "dedupe_paths",
    "first_of_month",
    "legacy_flat_mirror_data_path",
    "kline_processing_chunks",
    "kline_relative_location",
    "normalize_binance_symbol_input",
    "normalize_frequency_id",
    "parse_frequency_seconds",
    "trade_processing_chunks",
    "trade_relative_location",
]
