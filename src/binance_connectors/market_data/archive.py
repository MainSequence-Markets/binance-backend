"""Read Binance Vision monthly and daily files, with optional REST support."""

from __future__ import annotations

import csv
import io
import os
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from .binance_raw_locations import kline_relative_location
from .binance_raw_storage import MissingRawFile, materialize_raw_zip_file


def _files_only():
    return os.getenv("BINANCE_UPDATES_SOURCE", "").strip().lower() == "vision"


def enabled():
    if _files_only():
        return True
    return os.getenv("BINANCE_USE_ARCHIVES", "").lower() in {"true", "1", "yes"} or bool(
        os.getenv("BINANCE_RAW_FILE_MIRROR_ROOT") or os.getenv("BINANCE_RAW_FILE_CACHE_DIR")
    )


def _milliseconds(value):
    stamp = int(value)
    return stamp // 1000 if stamp >= 10**15 else stamp


def _archive_rows(*, family, symbol, date, daily=False):
    if not symbol.isalnum():
        raise ValueError("Invalid archive symbol.")
    location = kline_relative_location(
        source_kind="spot" if family == "spot" else "usdm_perpetual",
        binance_symbol=symbol,
        frequency_id="1d",
        chunk_date=date,
        daily_file=daily,
    )
    materialized = materialize_raw_zip_file(
        relative_path=location.relative_path,
        primary_url=location.primary_url,
        mirror_relative_paths=location.mirror_relative_paths,
    )
    try:
        with zipfile.ZipFile(materialized.path) as archive:
            member = archive.getinfo(location.csv_filename)
            if member.file_size > 1024 * 1024:
                raise ValueError("Unexpectedly large daily kline archive.")
            with archive.open(member) as stream:
                rows = []
                for values in csv.reader(io.TextIOWrapper(stream, encoding="utf-8-sig")):
                    if not values or values[0] in ("open_time", "Open time"):
                        continue
                    values[0] = _milliseconds(values[0])
                    values[6] = _milliseconds(values[6])
                    rows.append(values)
                return rows
    finally:
        materialized.cleanup()


def archive_month(*, family, symbol, month):
    return _archive_rows(family=family, symbol=symbol, date=month)


_DAY = 86_400_000


def _vision_pages(*, family, symbol, start, stop):
    """Read final daily candles without a dependency on the trading REST service.

    Older months before the first published file may predate the listing. After the
    first observation every day must be present. Never advance past a missing day.
    """
    if start % _DAY or stop % _DAY:
        raise ValueError("Vision daily boundaries must be UTC midnight.")
    if start >= stop:
        return
    first = pd.Timestamp(start, unit="ms", tz="UTC").replace(day=1)
    last = pd.Timestamp(stop - 1, unit="ms", tz="UTC").normalize().replace(day=1)
    months = pd.date_range(first, last, freq="MS")

    def read_month(month):
        if month + pd.offsets.MonthBegin() > pd.Timestamp(stop, unit="ms", tz="UTC"):
            return []
        try:
            return archive_month(family=family, symbol=symbol, month=month)
        except MissingRawFile:
            return []

    def read_day(timestamp):
        date = pd.Timestamp(timestamp, unit="ms", tz="UTC")
        rows = _archive_rows(family=family, symbol=symbol, date=date, daily=True)
        if len(rows) != 1 or rows[0][0] != timestamp:
            raise ValueError("Unexpected Binance daily file contents.")
        return rows[0]

    # Bounded parallelism, with results consumed in chronological order. A month
    # can be unavailable until the first Monday of the following month.
    # Only the initial history load can precede a listing. An incremental run
    # already has an observation and must fill the entire requested range.
    from .binance_bars import BinanceInstrumentBarsFetch

    started = start > int(BinanceInstrumentBarsFetch.OFFSET_START.timestamp() * 1000)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for month, rows in zip(months, pool.map(read_month, months), strict=True):
            left = max(start, int(month.timestamp() * 1000))
            right = min(stop, int((month + pd.offsets.MonthBegin()).timestamp() * 1000))
            by_day = {}
            for row in rows:
                t = row[0]
                if not left <= t < right:
                    continue
                if t % _DAY or t in by_day:
                    raise ValueError("Unexpected Binance monthly file timestamps.")
                by_day[t] = row
            if not started and not by_day and month < last - pd.offsets.MonthBegin():
                continue
            if not started and by_day:
                left = min(by_day)
            missing = [t for t in range(left, right, _DAY) if t not in by_day]
            for t, row in zip(missing, pool.map(read_day, missing), strict=True):
                by_day[t] = row
            page = [by_day[t] for t in range(left, right, _DAY)]
            if any(row[6] != row[0] + _DAY - 1 for row in page):
                raise ValueError("Invalid Binance daily candle close.")
            started = True
            yield page


def daily_pages(client, *, symbol, start, stop):
    """Use only gap-free archived observations. Request each missing interval from REST."""
    if _files_only():
        yield from _vision_pages(family=client.family, symbol=symbol, start=start, stop=stop)
        return
    cursor = start
    day = 86400000
    while cursor < stop:
        timestamp = pd.Timestamp(cursor, unit="ms", tz="UTC")
        month = timestamp.normalize().replace(day=1)
        boundary = int((month + pd.offsets.MonthBegin(1)).timestamp() * 1000)
        end = min(boundary, stop)
        rows = []
        if boundary <= stop:
            try:
                rows = [
                    row
                    for row in archive_month(family=client.family, symbol=symbol, month=month)
                    if cursor <= row[0] < end
                ]
            except MissingRawFile:
                pass
        if (
            not rows
            or [row[0] for row in rows] != list(range(cursor, end, day))
            or any(row[6] != row[0] + day - 1 for row in rows)
        ):
            rows = client.public(
                "/klines",
                symbol=symbol,
                interval="1d",
                startTime=cursor,
                endTime=end - 1,
                limit=1000,
            )
        yield rows
        cursor = end
