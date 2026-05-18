from __future__ import annotations

from types import SimpleNamespace
import unittest

from src.registration.utils import compare_asset_against_payload


class AssetRegistrationUtilsTests(unittest.TestCase):
    def test_compare_asset_against_payload_accepts_exact_match(self) -> None:
        asset = SimpleNamespace(
            unique_identifier="BTC/USDT__BINANCE",
            is_tradable=True,
            security_type="CRYPTO",
            security_type_2="CRYPTO",
            security_market_sector="Crypto",
            current_snapshot=SimpleNamespace(
                name="Binance Spot BTC/USDT",
                ticker="BTC/USDT",
                exchange_code="BINANCE",
                asset_ticker_group_id="BTC",
                venue_specific_properties={
                    "venue": "BINANCE",
                    "market_type": "SPOT",
                    "asset_kind": "spot",
                    "binance_symbol": "BTCUSDT",
                },
            ),
        )
        payload = {
            "unique_identifier": "BTC/USDT__BINANCE",
            "is_tradable": True,
            "security_type": "CRYPTO",
            "security_type_2": "CRYPTO",
            "security_market_sector": "Crypto",
            "snapshot": {
                "name": "Binance Spot BTC/USDT",
                "ticker": "BTC/USDT",
                "exchange_code": "BINANCE",
                "asset_ticker_group_id": "BTC",
                "venue_specific_properties": {
                    "venue": "BINANCE",
                    "market_type": "SPOT",
                    "asset_kind": "spot",
                    "binance_symbol": "BTCUSDT",
                },
            },
        }

        self.assertEqual(compare_asset_against_payload(asset, payload), [])

    def test_compare_asset_against_payload_reports_nested_mismatch(self) -> None:
        asset = SimpleNamespace(
            unique_identifier="BTC/USDT__BINANCE",
            is_tradable=True,
            security_type="CRYPTO",
            security_type_2="CRYPTO",
            security_market_sector="Crypto",
            current_snapshot=SimpleNamespace(
                name="Binance Spot BTC/USDT",
                ticker="BTC/USDT",
                exchange_code="BINANCE",
                asset_ticker_group_id="BTC",
                venue_specific_properties={
                    "venue": "BINANCE",
                    "market_type": "SPOT",
                    "asset_kind": "spot",
                    "binance_symbol": "BTCUSDC",
                },
            ),
        )
        payload = {
            "unique_identifier": "BTC/USDT__BINANCE",
            "is_tradable": True,
            "security_type": "CRYPTO",
            "security_type_2": "CRYPTO",
            "security_market_sector": "Crypto",
            "snapshot": {
                "name": "Binance Spot BTC/USDT",
                "ticker": "BTC/USDT",
                "exchange_code": "BINANCE",
                "asset_ticker_group_id": "BTC",
                "venue_specific_properties": {
                    "venue": "BINANCE",
                    "market_type": "SPOT",
                    "asset_kind": "spot",
                    "binance_symbol": "BTCUSDT",
                },
            },
        }

        mismatches = compare_asset_against_payload(asset, payload)

        self.assertEqual(len(mismatches), 1)
        self.assertIn("snapshot.venue_specific_properties.binance_symbol", mismatches[0])


if __name__ == "__main__":
    unittest.main()
