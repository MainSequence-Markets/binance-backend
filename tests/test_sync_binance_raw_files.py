from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "sync_binance_raw_files.py"


def _load_script_module():
    spec = importlib.util.spec_from_file_location(
        "sync_binance_raw_files_for_tests",
        SCRIPT_PATH,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load script module from {SCRIPT_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class SyncBinanceRawFilesScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = _load_script_module()

    def test_parser_defaults_cover_both_asset_classes_and_full_history(self) -> None:
        parser = self.script.build_parser()

        args = parser.parse_args(
            [
                "--destination-root",
                "/tmp/binance-raw",
                "--dry-run",
            ]
        )

        self.assertEqual(args.asset_class, self.script.BOTH_ASSET_CLASS)
        self.assertEqual(args.data_kind, self.script.TRADES_DATA_KIND)
        self.assertIsNone(args.symbols)
        self.assertEqual(args.top_n, self.script.DEFAULT_TOP_N)
        self.assertEqual(args.quote_asset, self.script.DEFAULT_QUOTE_ASSET)
        self.assertEqual(args.start_date, self.script.DEFAULT_START_DATE)
        self.assertEqual(
            args.end_date,
            (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)).isoformat(),
        )
        self.assertIsNone(args.frequency_id)

    def test_build_locations_uses_explicit_symbols_for_both_asset_classes(self) -> None:
        parser = self.script.build_parser()
        args = parser.parse_args(
            [
                "--asset-class",
                self.script.BOTH_ASSET_CLASS,
                "--data-kind",
                self.script.TRADES_DATA_KIND,
                "--symbols",
                "BTCUSDT",
                "ETH/USDT",
                "--start-date",
                "2018-01-01",
                "--end-date",
                "2018-01-31",
                "--destination-root",
                "/tmp/binance-raw",
                "--dry-run",
            ]
        )

        with patch.object(self.script, "logger"):
            items, selections = self.script._build_locations(args)

        self.assertEqual(
            [selection.asset_class for selection in selections],
            [self.script.SPOT_ASSET_CLASS, self.script.USDM_FUTURE_ASSET_CLASS],
        )
        self.assertEqual(selections[0].symbols, ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(selections[1].symbols, ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(len(items), 4)
        self.assertTrue(
            any(item["asset_class"] == self.script.SPOT_ASSET_CLASS for item in items)
        )
        self.assertTrue(
            any(item["asset_class"] == self.script.USDM_FUTURE_ASSET_CLASS for item in items)
        )

    def test_resolve_symbols_without_explicit_symbols_uses_top_n_selectors(self) -> None:
        parser = self.script.build_parser()
        args = parser.parse_args(
            [
                "--data-kind",
                self.script.TRADES_DATA_KIND,
                "--destination-root",
                "/tmp/binance-raw",
                "--dry-run",
            ]
        )
        spot_symbol = types.SimpleNamespace(symbol="BTCUSDT", display_symbol="BTC/USDT")
        eth_symbol = types.SimpleNamespace(symbol="ETHUSDT", display_symbol="ETH/USDT")
        future_symbol = types.SimpleNamespace(symbol="BTCUSDT", display_symbol="BTC/USDT")
        spot_selection = types.SimpleNamespace(
            selected_symbols=[spot_symbol, eth_symbol],
            missing_market_cap_symbols=["XRP"],
        )
        usdm_selection = types.SimpleNamespace(
            selected_spot_symbols=[spot_symbol, eth_symbol],
            selected_perpetual_symbols=[future_symbol],
            missing_market_cap_symbols=["XRP"],
            missing_top_spot_pairs_without_trading_future=["ETH/USDT"],
        )
        spot_universe = types.SimpleNamespace(selection=spot_selection)
        usdm_universe = types.SimpleNamespace(selection=usdm_selection)

        with patch.object(
            self.script,
            "resolve_top_market_cap_spot_universe",
            return_value=spot_universe,
        ) as resolve_spot_mock, patch.object(
            self.script,
            "resolve_top_market_cap_usdm_universe",
            return_value=usdm_universe,
        ) as resolve_usdm_mock:
            with patch.object(self.script, "logger"):
                selections = self.script._resolve_asset_class_symbols(args)

        self.assertEqual(
            [selection.asset_class for selection in selections],
            [self.script.SPOT_ASSET_CLASS, self.script.USDM_FUTURE_ASSET_CLASS],
        )
        self.assertEqual(selections[0].symbols, ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(selections[1].symbols, ["BTCUSDT"])
        resolve_spot_mock.assert_called_once_with(
            top_n=self.script.DEFAULT_TOP_N,
            quote_asset=self.script.DEFAULT_QUOTE_ASSET,
            force_refresh_market_cap_state=False,
        )
        resolve_usdm_mock.assert_called_once_with(
            top_n=self.script.DEFAULT_TOP_N,
            quote_asset=self.script.DEFAULT_QUOTE_ASSET,
            force_refresh_market_cap_state=False,
        )

    def test_klines_default_frequency_is_daily(self) -> None:
        parser = self.script.build_parser()
        args = parser.parse_args(
            [
                "--data-kind",
                self.script.KLINES_DATA_KIND,
                "--asset-class",
                self.script.SPOT_ASSET_CLASS,
                "--symbols",
                "BTCUSDT",
                "--start-date",
                "2024-01-01",
                "--end-date",
                "2024-01-31",
                "--destination-root",
                "/tmp/binance-raw",
                "--dry-run",
            ]
        )

        self.assertEqual(self.script._resolved_frequency_id(args), self.script.DEFAULT_KLINE_FREQUENCY_ID)
        with patch.object(self.script, "logger"):
            items, _ = self.script._build_locations(args)

        self.assertEqual(len(items), 1)
        self.assertEqual(
            items[0]["relative_path"],
            "data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2024-01.zip",
        )
        self.assertEqual(
            items[0]["primary_url"],
            "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2024-01.zip",
        )

    def test_sync_item_logs_asset_context(self) -> None:
        sync_result = types.SimpleNamespace(
            status="uploaded",
            uploaded_paths=("binance/spot/BTCUSDT-trades-2025-08.zip",),
            skipped_paths=(),
            target_paths=("binance/spot/BTCUSDT-trades-2025-08.zip",),
        )
        item = {
            "asset_class": self.script.SPOT_ASSET_CLASS,
            "symbol": "BTCUSDT",
            "relative_path": "data/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
            "primary_url": "https://data.binance.vision/data/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
            "mirror_relative_paths": (
                "binance/spot/BTCUSDT-trades-2025-08.zip",
                "binance/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
            ),
        }

        with patch.object(
            self.script,
            "sync_raw_location_to_mirror",
            return_value=sync_result,
        ) as sync_mock, patch.object(self.script, "logger") as logger_mock:
            result = self.script._sync_item(item, destination_root="/tmp/binance-raw")

        self.assertEqual(result["status"], "uploaded")
        sync_mock.assert_called_once()
        self.assertEqual(logger_mock.info.call_count, 2)
        start_call = logger_mock.info.call_args_list[0]
        finish_call = logger_mock.info.call_args_list[1]
        self.assertEqual(start_call.args[0], "Starting raw file sync")
        self.assertEqual(start_call.kwargs["asset_class"], self.script.SPOT_ASSET_CLASS)
        self.assertEqual(start_call.kwargs["symbol"], "BTCUSDT")
        self.assertEqual(finish_call.args[0], "Completed raw file sync")
        self.assertEqual(finish_call.kwargs["status"], "uploaded")

    def test_sync_item_skips_missing_raw_file(self) -> None:
        item = {
            "asset_class": self.script.SPOT_ASSET_CLASS,
            "symbol": "BTCUSDT",
            "relative_path": "data/spot/daily/trades/BTCUSDT/BTCUSDT-trades-2026-03-30.zip",
            "primary_url": "https://data.binance.vision/data/spot/daily/trades/BTCUSDT/BTCUSDT-trades-2026-03-30.zip",
            "mirror_relative_paths": (
                "binance/spot/BTCUSDT-trades-2026-03-30.zip",
                "binance/spot/daily/trades/BTCUSDT/BTCUSDT-trades-2026-03-30.zip",
            ),
        }

        with patch.object(
            self.script,
            "sync_raw_location_to_mirror",
            side_effect=self.script.MissingRawFile(item["primary_url"]),
        ), patch.object(self.script, "logger") as logger_mock:
            result = self.script._sync_item(item, destination_root="/tmp/binance-raw")

        self.assertEqual(result["status"], "skipped_missing")
        self.assertEqual(result["uploaded_paths"], [])
        self.assertEqual(result["target_paths"], ["binance/spot/BTCUSDT-trades-2026-03-30.zip"])
        logger_mock.warning.assert_called_once()

    def test_main_continues_when_one_raw_file_is_missing(self) -> None:
        items = [
            {
                "asset_class": self.script.SPOT_ASSET_CLASS,
                "symbol": "BTCUSDT",
                "relative_path": "data/spot/daily/trades/BTCUSDT/BTCUSDT-trades-2026-03-30.zip",
                "primary_url": "https://data.binance.vision/data/spot/daily/trades/BTCUSDT/BTCUSDT-trades-2026-03-30.zip",
                "mirror_relative_paths": (
                    "binance/spot/BTCUSDT-trades-2026-03-30.zip",
                    "binance/spot/daily/trades/BTCUSDT/BTCUSDT-trades-2026-03-30.zip",
                ),
            },
            {
                "asset_class": self.script.SPOT_ASSET_CLASS,
                "symbol": "ETHUSDT",
                "relative_path": "data/spot/monthly/trades/ETHUSDT/ETHUSDT-trades-2026-02.zip",
                "primary_url": "https://data.binance.vision/data/spot/monthly/trades/ETHUSDT/ETHUSDT-trades-2026-02.zip",
                "mirror_relative_paths": (
                    "binance/spot/ETHUSDT-trades-2026-02.zip",
                    "binance/spot/monthly/trades/ETHUSDT/ETHUSDT-trades-2026-02.zip",
                ),
            },
        ]
        selection = types.SimpleNamespace(
            asset_class=self.script.SPOT_ASSET_CLASS,
            symbols=["BTCUSDT", "ETHUSDT"],
            selection_summary={
                "asset_class": self.script.SPOT_ASSET_CLASS,
                "selection_source": "explicit_symbols",
                "symbols": ["BTCUSDT", "ETHUSDT"],
            },
        )
        uploaded_result = types.SimpleNamespace(
            status="uploaded",
            uploaded_paths=("binance/spot/ETHUSDT-trades-2026-02.zip",),
            skipped_paths=(),
            target_paths=("binance/spot/ETHUSDT-trades-2026-02.zip",),
        )

        stdout = io.StringIO()
        with patch.object(
            self.script,
            "_build_locations",
            return_value=(items, [selection]),
        ), patch.object(
            self.script,
            "sync_raw_location_to_mirror",
            side_effect=[
                self.script.MissingRawFile(items[0]["primary_url"]),
                uploaded_result,
            ],
        ), patch.object(self.script, "logger"), patch("sys.stdout", stdout):
            exit_code = self.script.main(
                [
                    "--symbols",
                    "BTCUSDT",
                    "ETHUSDT",
                    "--destination-root",
                    "/tmp/binance-raw",
                    "--max-workers",
                    "1",
                ]
            )

        summary = json.loads(stdout.getvalue())
        self.assertEqual(exit_code, 0)
        self.assertEqual(summary["uploaded_files"], 1)
        self.assertEqual(summary["skipped_missing_files"], 1)
        self.assertEqual(len(summary["results"]), 2)


if __name__ == "__main__":
    unittest.main()
