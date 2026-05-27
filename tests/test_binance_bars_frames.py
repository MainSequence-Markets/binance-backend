from __future__ import annotations

import importlib
import sys
import types
import unittest
from unittest.mock import patch

import pandas as pd


class BinanceBarFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        fake_mainsequence = types.ModuleType("mainsequence")
        fake_client = types.ModuleType("mainsequence.client")
        fake_client.AssetMixin = object
        fake_mainsequence.client = fake_client

        fake_assets = types.ModuleType("src.assets")
        fake_assets.fetch_binance_spot_exchange_info = lambda: {}
        fake_assets.fetch_binance_usdm_futures_exchange_info = lambda: {}
        fake_assets.load_binance_spot_symbols = lambda exchange_info: []
        fake_assets.load_binance_usdm_perpetual_symbols = lambda exchange_info: []

        cls._module_patcher = patch.dict(
            sys.modules,
            {
                "mainsequence": fake_mainsequence,
                "mainsequence.client": fake_client,
                "src.assets": fake_assets,
            },
        )
        cls._module_patcher.start()
        cls._support = importlib.import_module("src.data_nodes.binance_bars_support")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._module_patcher.stop()
        sys.modules.pop("src.data_nodes.binance_bars_support", None)

    def test_time_bar_frame_uses_ns_utc_index(self) -> None:
        frame = self._support._build_time_bar_frame_from_agg(
            global_agg={
                1700000000000: {
                    "open": 1.0,
                    "close": 1.5,
                    "high": 2.0,
                    "low": 0.5,
                    "volume": 10.0,
                    "sum_price_qty": 12.0,
                    "first_trade_time": 1700000000000,
                    "last_trade_time": 1700000005000,
                    "first_trade_id": 1,
                    "last_trade_id": 2,
                }
            },
            sec_per_bar=60,
        )

        self.assertEqual(str(frame.index.dtype), "datetime64[ns, UTC]")
        self.assertEqual(str(frame["open_time"].dtype), "int64")
        self.assertEqual(
            frame["open_time"].iloc[0],
            pd.to_datetime(1700000000000, unit="ms", utc=True).value,
        )

    def test_kline_frame_preserves_microsecond_and_nanosecond_source_epochs(self) -> None:
        raw_microseconds = pd.DataFrame(
            [
                [1700000000000000, 1.0, 2.0, 0.5, 1.5, 10.0, 1700000059999000, 12.0, 3, 4.0, 5.0, 0],
            ]
        )
        microseconds = self._support._normalize_kline_dataframe(raw_microseconds)

        self.assertEqual(str(microseconds.index.dtype), "datetime64[ns, UTC]")
        self.assertEqual(
            microseconds["open_time"].iloc[0],
            pd.to_datetime(1700000000000000, unit="us", utc=True).value,
        )
        self.assertEqual(
            microseconds.index[0],
            pd.to_datetime(1700000059999000, unit="us", utc=True),
        )

        raw_nanoseconds = pd.DataFrame(
            [
                [1700000000000000000, 1.0, 2.0, 0.5, 1.5, 10.0, 1700000059999000000, 12.0, 3, 4.0, 5.0, 0],
            ]
        )
        nanoseconds = self._support._normalize_kline_dataframe(raw_nanoseconds)

        self.assertEqual(str(nanoseconds.index.dtype), "datetime64[ns, UTC]")
        self.assertEqual(
            nanoseconds["open_time"].iloc[0],
            pd.to_datetime(1700000000000000000, unit="ns", utc=True).value,
        )
        self.assertEqual(
            nanoseconds.index[0],
            pd.to_datetime(1700000059999000000, unit="ns", utc=True),
        )


if __name__ == "__main__":
    unittest.main()
