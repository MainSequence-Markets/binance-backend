from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

import mainsequence.client as msc
import pandas as pd

from .assets import (
    fetch_binance_spot_exchange_info,
    fetch_binance_usdm_futures_exchange_info,
    load_binance_spot_symbols,
    load_binance_usdm_perpetual_symbols,
)
from .http_utils import DEFAULT_USER_AGENT, build_ssl_context
from .settings import (
    BINANCE_RAW_FILE_CACHE_DIR_ENV,
    BINANCE_RAW_FILE_MAX_RETRIES_ENV,
    BINANCE_RAW_FILE_MIRROR_ROOT_ENV,
    BINANCE_RAW_FILE_S3_ENDPOINT_URL_ENV,
    BINANCE_RAW_FILE_SPOT_DATA_PATH_ENV,
    BINANCE_RAW_FILE_TIMEOUT_SECONDS_ENV,
    BINANCE_RAW_FILE_USDM_DATA_PATH_ENV,
    BINANCE_VISION_BASE_URL,
    BINANCE_VISION_SPOT_DATA_PATH,
    BINANCE_VISION_USDM_DATA_PATH,
)

UTC = dt.timezone.utc
SPOT_SOURCE_KIND = "spot"
USDM_PERPETUAL_SOURCE_KIND = "usdm_perpetual"
KLINE_BATCH_UPDATE_DAYS = 30 * 12 * 8
DEFAULT_TRADE_BATCH_UPDATE_DAYS = 90
LAST_AVAILABLE_DAYS = 1
LOCAL_MIRROR_SCHEMES = {"", "file"}
S3_MIRROR_SCHEME = "s3"


@dataclass(frozen=True)
class BinanceAssetBinding:
    asset: msc.AssetMixin
    unique_identifier: str
    binance_symbol: str
    source_kind: str
    venue: str
    market_type: str
    asset_kind: str


@dataclass
class _MaterializedRawFile:
    path: Path
    delete_after_use: bool = False

    def cleanup(self) -> None:
        if self.delete_after_use:
            self.path.unlink(missing_ok=True)


@dataclass
class _InformationBarState:
    threshold: float = 0.0
    cumulative_imbalance: float = 0.0
    bar_open: float = 0.0
    bar_high: float = 0.0
    bar_low: float = 0.0
    bar_volume: float = 0.0
    bar_sum_price_qty: float = 0.0
    bar_start_time_ms: int = 0
    last_price: float = 0.0
    last_direction: int = 1
    warmup_imbalances: list[float] | None = None
    bars_completed: int = 0
    expected_volume_per_bar: float = 0.0
    ema_alpha: float = 0.0
    warmup_bars: int = 0

    def __post_init__(self) -> None:
        if self.warmup_imbalances is None:
            self.warmup_imbalances = []


@dataclass(frozen=True)
class _TradeProcessingChunk:
    date: pd.Timestamp
    is_daily: bool


@dataclass(frozen=True)
class _BinanceRawLocation:
    relative_path: str
    primary_url: str
    csv_filename: str
    mirror_relative_paths: tuple[str, ...] = ()


class _MissingRawFile(RuntimeError):
    pass


def _env_int(name: str, default: int) -> int:
    raw_value = os.environ.get(name)
    if raw_value is None or raw_value.strip() == "":
        return default
    return int(raw_value)


def _request_json_payload(url: str, *, timeout_seconds: int, source_name: str) -> Any:
    request = Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    try:
        with urlopen(request, context=build_ssl_context(), timeout=timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(f"{source_name} request failed with HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"{source_name} request failed: {exc.reason}") from exc


def _coerce_data_frequency(frequency_id: str) -> msc.DataFrequency | None:
    try:
        return msc.DataFrequency(frequency_id)
    except Exception:
        return None


def _normalize_frequency_id(frequency_id: str) -> str:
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


def _parse_frequency_seconds(frequency_id: str) -> int:
    normalized = _normalize_frequency_id(frequency_id)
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


def _raw_data_path(env_name: str, default: str) -> str:
    raw_value = os.environ.get(env_name)
    if raw_value is None or raw_value.strip() == "":
        return default
    return raw_value.strip().strip("/")


def _canonical_data_path(source_kind: str) -> str:
    return (
        BINANCE_VISION_SPOT_DATA_PATH
        if source_kind == SPOT_SOURCE_KIND
        else BINANCE_VISION_USDM_DATA_PATH
    )


def _configured_mirror_data_path(source_kind: str) -> str:
    if source_kind == SPOT_SOURCE_KIND:
        return _raw_data_path(BINANCE_RAW_FILE_SPOT_DATA_PATH_ENV, BINANCE_VISION_SPOT_DATA_PATH)
    return _raw_data_path(BINANCE_RAW_FILE_USDM_DATA_PATH_ENV, BINANCE_VISION_USDM_DATA_PATH)


def _mirror_data_path(source_kind: str) -> str:
    configured_path = _configured_mirror_data_path(source_kind)
    if source_kind != USDM_PERPETUAL_SOURCE_KIND:
        return configured_path
    if configured_path.endswith("/um"):
        return configured_path
    return f"{configured_path}/um"


def _legacy_flat_mirror_data_path(source_kind: str) -> str:
    configured_path = _configured_mirror_data_path(source_kind)
    if source_kind != USDM_PERPETUAL_SOURCE_KIND:
        return configured_path
    if configured_path.endswith("/um"):
        return configured_path.rsplit("/um", 1)[0]
    return configured_path


def _first_of_month(ts: pd.Timestamp) -> pd.Timestamp:
    return ts.replace(day=1)


def _as_utc_timestamp(value: dt.datetime | pd.Timestamp) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        return timestamp.tz_localize(UTC)
    return timestamp.tz_convert(UTC)


def _ensure_utc_ns_datetime_index(index: pd.Index) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(index.astype("datetime64[ns, UTC]"), name=index.name)


def _infer_epoch_unit(values: pd.Series) -> str:
    max_abs_value = int(values.abs().max())
    if max_abs_value >= 10**17:
        return "ns"
    if max_abs_value >= 10**14:
        return "us"
    if max_abs_value >= 10**11:
        return "ms"
    return "s"


def _epoch_series_to_utc_ns(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    if numeric.dropna().empty:
        return pd.to_datetime(numeric, utc=True).astype("datetime64[ns, UTC]")
    unit = _infer_epoch_unit(numeric.dropna())
    return pd.to_datetime(numeric, unit=unit, utc=True).astype("datetime64[ns, UTC]")


def _kline_processing_chunks(date_range: pd.DatetimeIndex, frequency_id: str) -> list[pd.Timestamp]:
    if _normalize_frequency_id(frequency_id) != "1d":
        return list(date_range)

    month_starts: dict[tuple[int, int], pd.Timestamp] = {}
    for ts in date_range:
        key = (ts.year, ts.month)
        month_starts.setdefault(key, _first_of_month(ts))
    return list(month_starts.values())


def _trade_processing_chunks(
    date_range: pd.DatetimeIndex,
    *,
    limit_update_time: dt.datetime | None,
) -> list[_TradeProcessingChunk]:
    processing_chunks: list[_TradeProcessingChunk] = []
    processed_months: set[tuple[int, int]] = set()
    limit_for_check = (
        _as_utc_timestamp(limit_update_time).date()
        if limit_update_time is not None
        else dt.datetime.now(UTC).date()
    )

    for ts in date_range:
        is_daily = (limit_for_check - ts.date()).days <= 33
        if is_daily:
            processing_chunks.append(_TradeProcessingChunk(date=ts, is_daily=True))
            continue

        key = (ts.year, ts.month)
        if key not in processed_months:
            processing_chunks.append(
                _TradeProcessingChunk(date=_first_of_month(ts), is_daily=False)
            )
            processed_months.add(key)
    return processing_chunks


def _range_window(
    date_range: pd.DatetimeIndex,
    *,
    limit_update_time: dt.datetime | None,
) -> tuple[pd.Timestamp, pd.Timestamp | None]:
    lower_bound = pd.Timestamp(date_range.min())
    if lower_bound.tzinfo is None:
        lower_bound = lower_bound.tz_localize(UTC)
    else:
        lower_bound = lower_bound.tz_convert(UTC)

    if limit_update_time is not None:
        return lower_bound, _as_utc_timestamp(limit_update_time)

    upper_bound = pd.Timestamp(date_range.max())
    if upper_bound.tzinfo is None:
        upper_bound = upper_bound.tz_localize(UTC)
    else:
        upper_bound = upper_bound.tz_convert(UTC)
    return lower_bound, upper_bound + pd.Timedelta(days=1)


def _filter_frame_to_requested_range(
    frame: pd.DataFrame,
    *,
    date_range: pd.DatetimeIndex,
    limit_update_time: dt.datetime | None,
) -> pd.DataFrame:
    if frame.empty:
        return frame

    lower_bound, upper_bound = _range_window(date_range, limit_update_time=limit_update_time)
    filtered = frame[frame.index >= lower_bound]
    if upper_bound is None:
        return filtered
    if limit_update_time is not None:
        return filtered[filtered.index <= upper_bound]
    return filtered[filtered.index < upper_bound]


def _coerce_trade_bool(value: Any) -> bool | None:
    if pd.isna(value):
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    normalized = str(value).strip().lower()
    if normalized in {"true", "1"}:
        return True
    if normalized in {"false", "0"}:
        return False
    return None


def _normalize_trade_chunk(
    raw_chunk: pd.DataFrame,
    *,
    source_kind: str,
    sort_rows: bool = True,
) -> pd.DataFrame:
    if raw_chunk.empty:
        return pd.DataFrame()

    expected_columns = (
        ["trade_id", "price", "qty", "quoteQty", "time", "isBuyerMaker", "isBestMatch"]
        if source_kind == SPOT_SOURCE_KIND
        else ["trade_id", "price", "qty", "quoteQty", "time", "isBuyerMaker"]
    )
    chunk = raw_chunk.copy()
    chunk.columns = expected_columns

    first_cell = str(chunk.iloc[0, 0]).strip().lower()
    if first_cell in {"id", "trade_id"} or not first_cell.lstrip("-").isdigit():
        chunk = chunk.iloc[1:].copy()
        if chunk.empty:
            return pd.DataFrame()

    numeric_columns = ["trade_id", "price", "qty", "quoteQty", "time"]
    for column in numeric_columns:
        chunk[column] = pd.to_numeric(chunk[column], errors="coerce")
    chunk["isBuyerMaker"] = chunk["isBuyerMaker"].map(_coerce_trade_bool)
    chunk.dropna(subset=["trade_id", "price", "qty", "quoteQty", "time", "isBuyerMaker"], inplace=True)
    if chunk.empty:
        return pd.DataFrame()

    chunk["trade_id"] = chunk["trade_id"].astype("int64")
    chunk["time"] = chunk["time"].astype("int64")
    chunk["isBuyerMaker"] = chunk["isBuyerMaker"].astype("int64")
    if sort_rows:
        chunk.sort_values(["time", "trade_id"], inplace=True)
    return chunk


def _merge_time_bar_partial_into_agg(
    global_agg: dict[int, dict[str, Any]],
    partial: pd.DataFrame,
) -> None:
    for row in partial.itertuples():
        bar_id_start = int(row.Index)
        if bar_id_start not in global_agg:
            global_agg[bar_id_start] = {
                "open": float(row.open),
                "close": float(row.close),
                "high": float(row.high),
                "low": float(row.low),
                "volume": float(row.volume),
                "sum_price_qty": float(row.sum_price_qty),
                "first_trade_time": int(row.first_trade_time),
                "last_trade_time": int(row.last_trade_time),
                "first_trade_id": int(row.first_trade_id),
                "last_trade_id": int(row.last_trade_id),
            }
            continue

        current = global_agg[bar_id_start]
        if (
            int(row.first_trade_time) < current["first_trade_time"]
            or (
                int(row.first_trade_time) == current["first_trade_time"]
                and int(row.first_trade_id) < current["first_trade_id"]
            )
        ):
            current["open"] = float(row.open)
            current["first_trade_time"] = int(row.first_trade_time)
            current["first_trade_id"] = int(row.first_trade_id)

        if (
            int(row.last_trade_time) > current["last_trade_time"]
            or (
                int(row.last_trade_time) == current["last_trade_time"]
                and int(row.last_trade_id) > current["last_trade_id"]
            )
        ):
            current["close"] = float(row.close)
            current["last_trade_time"] = int(row.last_trade_time)
            current["last_trade_id"] = int(row.last_trade_id)

        current["high"] = max(current["high"], float(row.high))
        current["low"] = min(current["low"], float(row.low))
        current["volume"] += float(row.volume)
        current["sum_price_qty"] += float(row.sum_price_qty)


def _build_time_bar_frame_from_agg(
    *,
    global_agg: dict[int, dict[str, Any]],
    sec_per_bar: int,
) -> pd.DataFrame:
    if not global_agg:
        return pd.DataFrame()

    records = []
    for bar_id_start, values in sorted(global_agg.items()):
        open_time = pd.to_datetime(bar_id_start, unit="ms", utc=True)
        records.append(
            {
                "time_index": open_time + pd.to_timedelta(sec_per_bar, unit="s"),
                "open": values["open"],
                "high": values["high"],
                "low": values["low"],
                "close": values["close"],
                "volume": values["volume"],
                "vwap": values["sum_price_qty"] / values["volume"] if values["volume"] else values["open"],
                "open_time": open_time,
            }
        )

    frame = pd.DataFrame.from_records(records).set_index("time_index")
    frame.index = _ensure_utc_ns_datetime_index(frame.index)
    frame["open_time"] = _epoch_series_to_utc_ns(frame["open_time"]).astype("int64")
    frame.index.name = "time_index"
    return frame


def _accumulate_time_bar_rows_from_zip(
    zip_path: Path,
    *,
    csv_filename: str,
    source_kind: str,
    frequency_id: str,
    chunksize: int,
    global_agg: dict[int, dict[str, Any]],
    lower_bound: pd.Timestamp | None = None,
    upper_bound: pd.Timestamp | None = None,
    upper_bound_inclusive: bool = False,
) -> None:
    sec_per_bar = _parse_frequency_seconds(frequency_id)
    step_ms = sec_per_bar * 1000
    lower_bound_ms = (
        int(_as_utc_timestamp(lower_bound).timestamp() * 1000)
        if lower_bound is not None
        else None
    )
    upper_bound_ms = (
        int(_as_utc_timestamp(upper_bound).timestamp() * 1000)
        if upper_bound is not None
        else None
    )

    with zipfile.ZipFile(zip_path) as zip_file:
        with zip_file.open(csv_filename) as csv_file:
            for raw_chunk in pd.read_csv(csv_file, header=None, low_memory=False, chunksize=chunksize):
                chunk = _normalize_trade_chunk(raw_chunk, source_kind=source_kind, sort_rows=False)
                if chunk.empty:
                    continue

                chunk["bar_id_start"] = (chunk["time"] // step_ms) * step_ms
                bar_time_index_ms = chunk["bar_id_start"] + step_ms
                if lower_bound_ms is not None:
                    chunk = chunk.loc[bar_time_index_ms >= lower_bound_ms].copy()
                    if chunk.empty:
                        continue
                    bar_time_index_ms = chunk["bar_id_start"] + step_ms
                if upper_bound_ms is not None:
                    if upper_bound_inclusive:
                        chunk = chunk.loc[bar_time_index_ms <= upper_bound_ms].copy()
                    else:
                        chunk = chunk.loc[bar_time_index_ms < upper_bound_ms].copy()
                    if chunk.empty:
                        continue

                chunk.sort_values(["time", "trade_id"], inplace=True)
                chunk["sum_price_qty"] = chunk["price"] * chunk["qty"]
                grouped = chunk.groupby("bar_id_start", sort=True)
                partial = pd.DataFrame(
                    {
                        "open": grouped["price"].first(),
                        "close": grouped["price"].last(),
                        "high": grouped["price"].max(),
                        "low": grouped["price"].min(),
                        "volume": grouped["qty"].sum(),
                        "sum_price_qty": grouped["sum_price_qty"].sum(),
                        "first_trade_time": grouped["time"].first(),
                        "last_trade_time": grouped["time"].last(),
                        "first_trade_id": grouped["trade_id"].first(),
                        "last_trade_id": grouped["trade_id"].last(),
                    }
                )
                _merge_time_bar_partial_into_agg(global_agg, partial)


def _build_time_bar_rows_from_zip(
    zip_path: Path,
    *,
    csv_filename: str,
    source_kind: str,
    frequency_id: str,
    chunksize: int,
    lower_bound: pd.Timestamp | None = None,
    upper_bound: pd.Timestamp | None = None,
    upper_bound_inclusive: bool = False,
) -> pd.DataFrame:
    sec_per_bar = _parse_frequency_seconds(frequency_id)
    global_agg: dict[int, dict[str, Any]] = {}
    _accumulate_time_bar_rows_from_zip(
        zip_path,
        csv_filename=csv_filename,
        source_kind=source_kind,
        frequency_id=frequency_id,
        chunksize=chunksize,
        global_agg=global_agg,
        lower_bound=lower_bound,
        upper_bound=upper_bound,
        upper_bound_inclusive=upper_bound_inclusive,
    )
    return _build_time_bar_frame_from_agg(global_agg=global_agg, sec_per_bar=sec_per_bar)


def _estimate_expected_volume_per_bar(
    zip_path: Path,
    *,
    csv_filename: str,
    source_kind: str,
    warmup_lookahead_trades: int,
) -> float:
    with zipfile.ZipFile(zip_path) as zip_file:
        with zip_file.open(csv_filename) as csv_file:
            warmup_df = pd.read_csv(csv_file, header=None, nrows=warmup_lookahead_trades, low_memory=False)
    warmup_df = _normalize_trade_chunk(warmup_df, source_kind=source_kind)
    if warmup_df.empty:
        return 1.0

    time_span_minutes = (warmup_df["time"].max() - warmup_df["time"].min()) / 60_000
    total_volume = warmup_df["qty"].sum()
    if time_span_minutes > 0 and total_volume > 0:
        return float(total_volume / time_span_minutes)
    return max(float(warmup_df["qty"].mean() * 25), 1.0)


def _update_information_bar_state(
    state: _InformationBarState,
    *,
    price: float,
    qty: float,
    time_ms: int,
) -> dict[str, Any] | None:
    if state.bar_start_time_ms == 0:
        state.bar_open = price
        state.bar_high = price
        state.bar_low = price
        state.bar_start_time_ms = time_ms

    state.bar_high = max(state.bar_high, price)
    state.bar_low = min(state.bar_low, price)
    state.bar_volume += qty
    state.bar_sum_price_qty += price * qty

    if price > state.last_price:
        direction = 1
    elif price < state.last_price:
        direction = -1
    else:
        direction = state.last_direction

    signed_volume = qty * direction
    state.cumulative_imbalance += signed_volume
    if direction != 0:
        state.last_direction = direction
    state.last_price = price

    threshold_active = state.threshold > 0
    if threshold_active:
        trigger = abs(state.cumulative_imbalance) >= state.threshold
    else:
        trigger = state.bar_volume >= state.expected_volume_per_bar

    if not trigger:
        return None

    vwap = state.bar_sum_price_qty / state.bar_volume if state.bar_volume else state.bar_open
    completed = {
        "open": state.bar_open,
        "high": state.bar_high,
        "low": state.bar_low,
        "close": price,
        "volume": state.bar_volume,
        "vwap": vwap,
        "open_time": pd.to_datetime(state.bar_start_time_ms, unit="ms", utc=True),
        "time_index": pd.to_datetime(time_ms, unit="ms", utc=True),
        "imbalance_at_close": state.cumulative_imbalance,
    }

    state.bars_completed += 1
    if not threshold_active:
        state.warmup_imbalances.append(abs(state.cumulative_imbalance))
        if state.bars_completed >= state.warmup_bars:
            state.threshold = sum(state.warmup_imbalances) / len(state.warmup_imbalances)
    else:
        state.threshold = ((1 - state.ema_alpha) * state.threshold) + (
            state.ema_alpha * abs(state.cumulative_imbalance)
        )

    state.cumulative_imbalance = 0.0
    state.bar_open = 0.0
    state.bar_high = 0.0
    state.bar_low = 0.0
    state.bar_volume = 0.0
    state.bar_sum_price_qty = 0.0
    state.bar_start_time_ms = 0
    return completed


def _build_information_bars_from_zip(
    zip_path: Path,
    *,
    csv_filename: str,
    source_kind: str,
    ema_alpha: float,
    warmup_bars: int,
    warmup_lookahead_trades: int,
    previous_state: _InformationBarState | None,
    chunksize: int,
) -> tuple[pd.DataFrame, _InformationBarState]:
    if previous_state is None:
        expected_volume_per_bar = _estimate_expected_volume_per_bar(
            zip_path,
            csv_filename=csv_filename,
            source_kind=source_kind,
            warmup_lookahead_trades=warmup_lookahead_trades,
        )
        state = _InformationBarState(
            threshold=0.0,
            cumulative_imbalance=0.0,
            warmup_imbalances=[],
            bars_completed=0,
            expected_volume_per_bar=expected_volume_per_bar,
        )
    else:
        state = previous_state

    state.ema_alpha = ema_alpha
    state.warmup_bars = warmup_bars

    completed_records: list[dict[str, Any]] = []
    with zipfile.ZipFile(zip_path) as zip_file:
        with zip_file.open(csv_filename) as csv_file:
            for raw_chunk in pd.read_csv(csv_file, header=None, low_memory=False, chunksize=chunksize):
                chunk = _normalize_trade_chunk(raw_chunk, source_kind=source_kind)
                if chunk.empty:
                    continue

                for row in chunk.itertuples(index=False):
                    completed = _update_information_bar_state(
                        state,
                        price=float(row.price),
                        qty=float(row.qty),
                        time_ms=int(row.time),
                    )
                    if completed is not None:
                        completed_records.append(completed)

    if not completed_records:
        return pd.DataFrame(), state

    frame = pd.DataFrame.from_records(completed_records).set_index("time_index")
    frame.index = _ensure_utc_ns_datetime_index(frame.index)
    frame["open_time"] = _epoch_series_to_utc_ns(frame["open_time"]).astype("int64")
    frame.index.name = "time_index"
    return frame, state


def _normalize_kline_dataframe(raw_frame: pd.DataFrame) -> pd.DataFrame:
    if raw_frame.empty:
        return pd.DataFrame()

    frame = raw_frame.copy()
    frame.columns = [
        "open_time",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "close_time",
        "quote_asset_volume",
        "number_of_trades",
        "taker_buy_base_asset_volume",
        "taker_buy_quote_asset_volume",
        "ignore",
    ]

    first_cell = str(frame.iloc[0, 0]).strip().lower()
    if first_cell == "open_time" or not first_cell.lstrip("-").isdigit():
        frame = frame.iloc[1:].copy()
        if frame.empty:
            return pd.DataFrame()

    numeric_columns = [
        "open_time",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "close_time",
        "quote_asset_volume",
        "number_of_trades",
        "taker_buy_base_asset_volume",
        "taker_buy_quote_asset_volume",
    ]
    for column in numeric_columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame.dropna(subset=["open_time", "close_time", "open", "high", "low", "close"], inplace=True)
    if frame.empty:
        return pd.DataFrame()

    frame["open_time"] = _epoch_series_to_utc_ns(frame["open_time"]).astype("int64")
    frame["close_time"] = _epoch_series_to_utc_ns(frame["close_time"])
    frame.drop(columns=["ignore"], inplace=True)
    frame.set_index("close_time", inplace=True)
    frame.index = _ensure_utc_ns_datetime_index(frame.index)
    frame.index.name = "time_index"
    return frame


def _build_kline_frame_from_zip(zip_path: Path, *, csv_filename: str) -> pd.DataFrame:
    with zipfile.ZipFile(zip_path) as zip_file:
        with zip_file.open(csv_filename) as csv_file:
            raw_frame = pd.read_csv(csv_file, header=None, low_memory=False)
    return _normalize_kline_dataframe(raw_frame)


def _candidate_local_path(root: str, relative_path: str) -> Path:
    parsed = urlparse(root)
    if parsed.scheme not in LOCAL_MIRROR_SCHEMES:
        raise ValueError(f"Unsupported local mirror root: {root!r}")
    base_path = Path(parsed.path if parsed.scheme == "file" else root).expanduser()
    return base_path / relative_path


def _candidate_remote_url(root: str, relative_path: str) -> str:
    return urljoin(root.rstrip("/") + "/", relative_path)


def _parse_s3_root(root: str) -> tuple[str, str]:
    parsed = urlparse(root)
    if parsed.scheme != S3_MIRROR_SCHEME:
        raise ValueError(f"Unsupported S3 mirror root: {root!r}")
    bucket = parsed.netloc.strip()
    prefix = parsed.path.strip("/")
    if not bucket:
        raise ValueError(f"S3 mirror root must include a bucket name: {root!r}")
    return bucket, prefix


def _build_s3_client():
    try:
        import boto3
        from botocore.config import Config
    except ModuleNotFoundError as exc:  # pragma: no cover - depends on optional extra.
        raise RuntimeError(
            "S3 raw-file mirrors require the optional 's3' extra. "
            "Install it with `uv sync --extra s3`."
        ) from exc

    endpoint_url = os.environ.get(BINANCE_RAW_FILE_S3_ENDPOINT_URL_ENV)
    region_name = os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION") or "us-east-1"
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        region_name=region_name,
        config=Config(s3={"addressing_style": "path"}),
    )


def _download_s3_object_to_path(
    root: str,
    *,
    relative_path: str,
    destination: Path,
) -> None:
    client = _build_s3_client()
    bucket, prefix = _parse_s3_root(root)
    key = "/".join(part for part in (prefix, relative_path.strip("/")) if part)

    try:
        client.download_file(bucket, key, str(destination))
    except Exception as exc:  # pragma: no cover - boto3 error surface varies by backend.
        try:
            from botocore.exceptions import ClientError
        except ModuleNotFoundError:
            ClientError = None

        if ClientError is not None and isinstance(exc, ClientError):
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            if error_code in {"404", "NoSuchKey", "NoSuchBucket", "NotFound"}:
                raise _MissingRawFile(f"s3://{bucket}/{key}") from exc
        raise RuntimeError(f"Failed to download Binance raw file from s3://{bucket}/{key}: {exc}") from exc


def _download_s3_to_cache_or_temp(root: str, *, relative_path: str, cache_path: Path | None) -> _MaterializedRawFile:
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = cache_path.with_suffix(cache_path.suffix + ".part")
        try:
            _download_s3_object_to_path(root, relative_path=relative_path, destination=temp_path)
            temp_path.replace(cache_path)
            return _MaterializedRawFile(path=cache_path)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp_file:
        temp_path = Path(temp_file.name)
    try:
        _download_s3_object_to_path(root, relative_path=relative_path, destination=temp_path)
        return _MaterializedRawFile(path=temp_path, delete_after_use=True)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _download_url_to_path(
    url: str,
    *,
    destination: Path,
    timeout_seconds: int,
) -> None:
    request = Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urlopen(request, context=build_ssl_context(), timeout=timeout_seconds) as response:
        with destination.open("wb") as handle:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)


def _download_to_cache_or_temp(url: str, *, cache_path: Path | None) -> _MaterializedRawFile:
    timeout_seconds = _env_int(BINANCE_RAW_FILE_TIMEOUT_SECONDS_ENV, 600)
    max_retries = _env_int(BINANCE_RAW_FILE_MAX_RETRIES_ENV, 3)
    last_error: Exception | None = None

    for attempt in range(1, max_retries + 1):
        try:
            if cache_path is not None:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                temp_path = cache_path.with_suffix(cache_path.suffix + ".part")
                _download_url_to_path(url, destination=temp_path, timeout_seconds=timeout_seconds)
                temp_path.replace(cache_path)
                return _MaterializedRawFile(path=cache_path)

            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp_file:
                temp_path = Path(temp_file.name)
            try:
                _download_url_to_path(url, destination=temp_path, timeout_seconds=timeout_seconds)
            except Exception:
                temp_path.unlink(missing_ok=True)
                raise
            return _MaterializedRawFile(path=temp_path, delete_after_use=True)
        except HTTPError as exc:
            if exc.code == 404:
                raise _MissingRawFile(url) from exc
            last_error = exc
        except URLError as exc:
            last_error = exc
        except Exception as exc:  # pragma: no cover - transport-layer fallback.
            last_error = exc

        if cache_path is not None:
            cache_path.with_suffix(cache_path.suffix + ".part").unlink(missing_ok=True)
        if attempt == max_retries:
            break

    if last_error is None:
        raise _MissingRawFile(url)
    raise RuntimeError(f"Failed to download Binance raw file from {url}: {last_error}") from last_error


def _dedupe_paths(paths: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(path.strip("/") for path in paths if path.strip("/")))


def _materialize_raw_zip_file(
    *,
    relative_path: str,
    primary_url: str,
    mirror_relative_paths: tuple[str, ...] = (),
    logger,
) -> _MaterializedRawFile:
    cache_root = os.environ.get(BINANCE_RAW_FILE_CACHE_DIR_ENV)
    if cache_root:
        cache_path = Path(cache_root).expanduser() / relative_path
        if cache_path.exists():
            logger.debug("Using cached Binance raw file %s", cache_path)
            return _MaterializedRawFile(path=cache_path)
    else:
        cache_path = None

    mirror_relative_paths = mirror_relative_paths or (relative_path,)
    mirror_root = os.environ.get(BINANCE_RAW_FILE_MIRROR_ROOT_ENV)
    if mirror_root:
        parsed = urlparse(mirror_root)
        if parsed.scheme in LOCAL_MIRROR_SCHEMES:
            for candidate_relative_path in mirror_relative_paths:
                mirror_path = _candidate_local_path(mirror_root, candidate_relative_path)
                if mirror_path.exists():
                    logger.debug("Using mirrored Binance raw file %s", mirror_path)
                    return _MaterializedRawFile(path=mirror_path)
        elif parsed.scheme in {"http", "https"}:
            for candidate_relative_path in mirror_relative_paths:
                mirror_url = _candidate_remote_url(mirror_root, candidate_relative_path)
                try:
                    return _download_to_cache_or_temp(mirror_url, cache_path=cache_path)
                except _MissingRawFile:
                    logger.debug("Mirror miss for %s", mirror_url)
        elif parsed.scheme == S3_MIRROR_SCHEME:
            for candidate_relative_path in mirror_relative_paths:
                try:
                    return _download_s3_to_cache_or_temp(
                        mirror_root,
                        relative_path=candidate_relative_path,
                        cache_path=cache_path,
                    )
                except _MissingRawFile:
                    logger.debug("Mirror miss for %s/%s", mirror_root.rstrip("/"), candidate_relative_path)
        else:
            raise ValueError(
                f"{BINANCE_RAW_FILE_MIRROR_ROOT_ENV} must be a local path, file:// path, "
                "HTTP/HTTPS root, or s3://bucket[/prefix] root."
            )

    return _download_to_cache_or_temp(primary_url, cache_path=cache_path)


def _trade_relative_location(
    binding: BinanceAssetBinding,
    chunk: _TradeProcessingChunk,
) -> _BinanceRawLocation:
    canonical_root = _canonical_data_path(binding.source_kind)
    mirror_root = _mirror_data_path(binding.source_kind)
    folder = "daily" if chunk.is_daily else "monthly"
    date_token = chunk.date.strftime("%Y-%m-%d" if chunk.is_daily else "%Y-%m")
    filename = f"{binding.binance_symbol}-trades-{date_token}.zip"
    relative_path = f"{canonical_root}/{folder}/trades/{binding.binance_symbol}/{filename}"
    return _BinanceRawLocation(
        relative_path=relative_path,
        primary_url=f"{BINANCE_VISION_BASE_URL}/{relative_path}",
        csv_filename=filename.replace(".zip", ".csv"),
        mirror_relative_paths=_dedupe_paths(
            [
                f"{mirror_root}/{folder}/trades/{binding.binance_symbol}/{filename}",
                relative_path,
            ]
        ),
    )


def _kline_relative_location(
    binding: BinanceAssetBinding,
    *,
    frequency_id: str,
    chunk_date: pd.Timestamp,
) -> _BinanceRawLocation:
    normalized_frequency = _normalize_frequency_id(frequency_id)
    is_daily = normalized_frequency != "1d"
    canonical_root = _canonical_data_path(binding.source_kind)
    mirror_root = _mirror_data_path(binding.source_kind)
    folder = "daily" if is_daily else "monthly"
    date_token = chunk_date.strftime("%Y-%m-%d" if is_daily else "%Y-%m")
    filename = f"{binding.binance_symbol}-{normalized_frequency}-{date_token}.zip"
    relative_path = (
        f"{canonical_root}/{folder}/klines/{binding.binance_symbol}/{normalized_frequency}/{filename}"
    )
    return _BinanceRawLocation(
        relative_path=relative_path,
        primary_url=f"{BINANCE_VISION_BASE_URL}/{relative_path}",
        csv_filename=filename.replace(".zip", ".csv"),
        mirror_relative_paths=_dedupe_paths(
            [
                f"{mirror_root}/{folder}/klines/{binding.binance_symbol}/{normalized_frequency}/{filename}",
                relative_path,
            ]
        ),
    )


def _spot_status_map() -> dict[str, str]:
    exchange_info = fetch_binance_spot_exchange_info()
    return {symbol.symbol.upper(): symbol.status for symbol in load_binance_spot_symbols(exchange_info)}


def _usdm_perpetual_status_map() -> dict[str, str]:
    exchange_info = fetch_binance_usdm_futures_exchange_info()
    return {
        symbol.symbol.upper(): symbol.status
        for symbol in load_binance_usdm_perpetual_symbols(exchange_info)
    }


__all__ = [
    "BinanceAssetBinding",
    "DEFAULT_TRADE_BATCH_UPDATE_DAYS",
    "KLINE_BATCH_UPDATE_DAYS",
    "LAST_AVAILABLE_DAYS",
    "SPOT_SOURCE_KIND",
    "USDM_PERPETUAL_SOURCE_KIND",
    "_InformationBarState",
    "_MissingRawFile",
    "_accumulate_time_bar_rows_from_zip",
    "_build_information_bars_from_zip",
    "_build_time_bar_frame_from_agg",
    "_build_kline_frame_from_zip",
    "_build_time_bar_rows_from_zip",
    "_coerce_data_frequency",
    "_env_int",
    "_filter_frame_to_requested_range",
    "_kline_processing_chunks",
    "_kline_relative_location",
    "_materialize_raw_zip_file",
    "_normalize_frequency_id",
    "_parse_frequency_seconds",
    "_range_window",
    "_request_json_payload",
    "_spot_status_map",
    "_trade_processing_chunks",
    "_trade_relative_location",
    "_usdm_perpetual_status_map",
]
