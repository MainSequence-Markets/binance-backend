"""Read completed months from Binance Vision before fetching the REST tail."""

from __future__ import annotations

import csv
import io
import os
import zipfile

import pandas as pd

from .binance_raw_locations import kline_relative_location
from .binance_raw_storage import MissingRawFile, materialize_raw_zip_file


def enabled():
    return os.getenv("BINANCE_USE_ARCHIVES", "").lower() in {"true", "1", "yes"} or bool(
        os.getenv("BINANCE_RAW_FILE_MIRROR_ROOT") or os.getenv("BINANCE_RAW_FILE_CACHE_DIR")
    )


def _milliseconds(value):
    stamp = int(value)
    return stamp // 1000 if stamp >= 10**15 else stamp


def archive_month(*, family, symbol, month):
    if not symbol.isalnum():
        raise ValueError("Invalid archive symbol.")
    location = kline_relative_location(
        source_kind="spot" if family == "spot" else "usdm_perpetual",
        binance_symbol=symbol,
        frequency_id="1d",
        chunk_date=month,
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


def daily_pages(client, *, symbol, start, stop):
    """Use only gap-free archived observations. Request each missing interval from REST."""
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
