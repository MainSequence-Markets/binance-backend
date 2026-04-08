from __future__ import annotations

import datetime as dt
import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

import src.binance_raw_storage as raw_storage
from src.binance_raw_locations import (
    SPOT_SOURCE_KIND,
    USDM_PERPETUAL_SOURCE_KIND,
    TradeProcessingChunk,
    trade_relative_location,
)
from src.binance_raw_storage import (
    MaterializedRawFile,
    MissingRawFile,
    materialize_raw_zip_file,
    sync_raw_location_to_mirror,
)
from src.settings import (
    BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS_ENV,
    BINANCE_RAW_FILE_MIRROR_ROOT_ENV,
    BINANCE_RAW_FILE_PRINT_PROGRESS_ENV,
    BINANCE_RAW_FILE_SPOT_DATA_PATH_ENV,
    BINANCE_RAW_FILE_USDM_DATA_PATH_ENV,
)


class BinanceRawStorageTests(unittest.TestCase):
    def _trade_location(self, *, date: str, is_daily: bool) -> object:
        return trade_relative_location(
            source_kind=SPOT_SOURCE_KIND,
            binance_symbol="BTCUSDT",
            chunk=TradeProcessingChunk(
                date=pd.Timestamp(date, tz=dt.timezone.utc),
                is_daily=is_daily,
            ),
        )

    def _usdm_trade_location(self, *, date: str, is_daily: bool) -> object:
        return trade_relative_location(
            source_kind=USDM_PERPETUAL_SOURCE_KIND,
            binance_symbol="BTCUSDT",
            chunk=TradeProcessingChunk(
                date=pd.Timestamp(date, tz=dt.timezone.utc),
                is_daily=is_daily,
            ),
        )

    def test_trade_location_exposes_canonical_nested_mirror_candidate(self) -> None:
        location = self._trade_location(date="2018-01-01", is_daily=False)

        self.assertTrue(
            location.relative_path.endswith("/monthly/trades/BTCUSDT/BTCUSDT-trades-2018-01.zip")
        )
        self.assertEqual(
            location.mirror_relative_paths,
            (
                location.relative_path,
            ),
        )

    def test_trade_location_keeps_primary_url_canonical_when_mirror_prefix_is_overridden(self) -> None:
        with patch.dict(
            os.environ,
            {BINANCE_RAW_FILE_SPOT_DATA_PATH_ENV: "binance/spot"},
            clear=False,
        ):
            location = self._trade_location(date="2025-08-01", is_daily=False)

        self.assertEqual(
            location.relative_path,
            "data/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
        )
        self.assertEqual(
            location.primary_url,
            "https://data.binance.vision/data/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
        )
        self.assertEqual(
            location.mirror_relative_paths,
            (
                "binance/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
                location.relative_path,
            ),
        )

    def test_usdm_trade_location_includes_um_nested_target(self) -> None:
        with patch.dict(
            os.environ,
            {BINANCE_RAW_FILE_USDM_DATA_PATH_ENV: "binance/futures"},
            clear=False,
        ):
            location = self._usdm_trade_location(date="2025-08-01", is_daily=False)

        self.assertEqual(
            location.relative_path,
            "data/futures/um/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
        )
        self.assertEqual(
            location.mirror_relative_paths,
            (
                "binance/futures/um/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
                location.relative_path,
            ),
        )

    def test_local_mirror_can_resolve_nested_trade_layout(self) -> None:
        location = self._trade_location(date="2025-07-30", is_daily=True)

        with TemporaryDirectory() as temp_dir:
            mirror_root = Path(temp_dir)
            nested_path = mirror_root / location.mirror_relative_paths[0]
            nested_path.parent.mkdir(parents=True, exist_ok=True)
            nested_path.write_bytes(b"test")

            with patch.dict(
                os.environ,
                {BINANCE_RAW_FILE_MIRROR_ROOT_ENV: str(mirror_root)},
                clear=False,
            ):
                materialized = materialize_raw_zip_file(
                    relative_path=location.relative_path,
                    primary_url=location.primary_url,
                    mirror_relative_paths=location.mirror_relative_paths,
                )

        self.assertEqual(materialized.path, nested_path)
        self.assertFalse(materialized.delete_after_use)

    def test_local_mirror_prefers_nested_trade_layout(self) -> None:
        location = self._trade_location(date="2025-07-30", is_daily=True)

        with TemporaryDirectory() as temp_dir:
            mirror_root = Path(temp_dir)
            nested_path = mirror_root / location.mirror_relative_paths[0]
            nested_path.parent.mkdir(parents=True, exist_ok=True)
            nested_path.write_bytes(b"nested")

            with patch.dict(
                os.environ,
                {BINANCE_RAW_FILE_MIRROR_ROOT_ENV: str(mirror_root)},
                clear=False,
            ):
                materialized = materialize_raw_zip_file(
                    relative_path=location.relative_path,
                    primary_url=location.primary_url,
                    mirror_relative_paths=location.mirror_relative_paths,
                )

        self.assertEqual(materialized.path, nested_path)

    def test_materialize_can_forbid_primary_download_on_miss(self) -> None:
        location = self._trade_location(date="2025-07-30", is_daily=True)

        with TemporaryDirectory() as temp_dir:
            with patch.dict(
                os.environ,
                {
                    BINANCE_RAW_FILE_MIRROR_ROOT_ENV: temp_dir,
                    BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS_ENV: "false",
                },
                clear=False,
            ):
                with self.assertRaises(MissingRawFile):
                    materialize_raw_zip_file(
                        relative_path=location.relative_path,
                        primary_url=location.primary_url,
                        mirror_relative_paths=location.mirror_relative_paths,
                    )

    def test_sync_raw_location_to_local_mirror_writes_nested_path(self) -> None:
        location = self._trade_location(date="2025-07-30", is_daily=True)

        with TemporaryDirectory() as temp_dir:
            source_path = Path(temp_dir) / "downloaded.zip"
            source_path.write_bytes(b"payload")

            with patch(
                "src.binance_raw_storage.download_url_to_temp",
                return_value=MaterializedRawFile(path=source_path),
            ):
                result = sync_raw_location_to_mirror(
                    location=location,
                    destination_root=temp_dir,
                )

            nested_path = Path(temp_dir) / location.mirror_relative_paths[0]
            self.assertEqual(result.status, "uploaded")
            self.assertEqual(result.uploaded_paths, (location.mirror_relative_paths[0],))
            self.assertTrue(nested_path.exists())
            self.assertEqual(nested_path.read_bytes(), b"payload")

    def test_download_url_to_path_can_print_terminal_progress(self) -> None:
        class _FakeResponse:
            def __init__(self, payload: bytes):
                self._stream = io.BytesIO(payload)
                self.headers = {"Content-Length": str(len(payload))}

            def read(self, size: int = -1) -> bytes:
                return self._stream.read(size)

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb) -> bool:
                del exc_type, exc, tb
                return False

        payload = b"x" * (2 * 1024 * 1024)
        with TemporaryDirectory() as temp_dir:
            destination = Path(temp_dir) / "BTCUSDT-trades-2025-08.zip"
            with patch.dict(
                os.environ,
                {BINANCE_RAW_FILE_PRINT_PROGRESS_ENV: "true"},
                clear=False,
            ), patch(
                "src.binance_raw_storage.urlopen",
                return_value=_FakeResponse(payload),
            ), patch(
                "src.binance_raw_storage.sys.stderr",
                new_callable=io.StringIO,
            ) as stderr:
                raw_storage._download_url_to_path(
                    "https://example.com/BTCUSDT-trades-2025-08.zip",
                    destination=destination,
                    timeout_seconds=1,
                    progress_label="data/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
                )

            output = stderr.getvalue()
            self.assertIn("[download] starting", output)
            self.assertIn("BTCUSDT-trades-2025-08.zip", output)
            self.assertIn("[download] completed", output)
            self.assertTrue(destination.exists())
            self.assertEqual(destination.read_bytes(), payload)


if __name__ == "__main__":
    unittest.main()
