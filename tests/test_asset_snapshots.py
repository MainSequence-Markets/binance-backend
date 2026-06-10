from __future__ import annotations

import datetime as dt
import unittest

from src.assets.asset_snapshots import (
    binance_exchange_code_from_unique_identifier,
    binance_symbol_from_unique_identifier,
    build_asset_snapshot_rows,
)


class AssetSnapshotHelperTests(unittest.TestCase):
    def test_symbol_resolution_uses_binance_symbol_prefix(self) -> None:
        self.assertEqual(binance_symbol_from_unique_identifier("BTC__BINANCE"), "BTC")
        self.assertEqual(
            binance_symbol_from_unique_identifier("BTC/USDT__BINANCE"),
            "BTC",
        )
        self.assertEqual(
            binance_symbol_from_unique_identifier("USDT__BINANCE_FUTURES"),
            "USDT",
        )

    def test_exchange_code_resolution_follows_identifier_suffix(self) -> None:
        self.assertEqual(
            binance_exchange_code_from_unique_identifier("BTC__BINANCE"),
            "BINANCE",
        )
        self.assertEqual(
            binance_exchange_code_from_unique_identifier("BTC/USDT__BINANCE_FUTURES"),
            "BINANCE_FUTURES",
        )

    def test_build_snapshot_rows_uses_symbol_for_name_and_ticker(self) -> None:
        timestamp = dt.datetime(2026, 6, 10, 12, 0, tzinfo=dt.timezone.utc)
        rows = build_asset_snapshot_rows(
            [
                {"asset_identifier": "BTC__BINANCE"},
                {"asset_identifier": "BTC/USDT__BINANCE", "symbol": "BTCUSDT"},
            ],
            time_index=timestamp,
        )

        self.assertEqual(
            [(row["name"], row["ticker"]) for row in rows],
            [("BTC", "BTC"), ("BTCUSDT", "BTCUSDT")],
        )
        self.assertTrue(all(row["time_index"] == timestamp for row in rows))


if __name__ == "__main__":
    unittest.main()
