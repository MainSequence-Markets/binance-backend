from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.cli.bars_datanode import (
    OhlcBarsDatanodeRunRequest,
    SPOT_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS,
    _resolve_assets_for_tickers,
    validate_ohlc_bars_request,
)


class BarsDatanodeRunnerTests(unittest.TestCase):
    def test_validate_accepts_asset_category_runtime_scope(self) -> None:
        request = OhlcBarsDatanodeRunRequest(
            frequency_id="1d",
            asset_category_unique_identifier="BINANCE__TOP_100_MCAP_SPOT",
        )

        validate_ohlc_bars_request(request)

    def test_validate_accepts_ticker_runtime_scope(self) -> None:
        request = OhlcBarsDatanodeRunRequest(
            frequency_id="1d",
            tickers=("BTC/USDT",),
            asset_class=SPOT_ASSET_CLASS,
        )

        validate_ohlc_bars_request(request)

    def test_validate_requires_exactly_one_runtime_scope(self) -> None:
        with self.assertRaisesRegex(ValueError, "exactly one runtime scope"):
            validate_ohlc_bars_request(
                OhlcBarsDatanodeRunRequest(
                    frequency_id="1d",
                )
            )

        with self.assertRaisesRegex(ValueError, "exactly one runtime scope"):
            validate_ohlc_bars_request(
                OhlcBarsDatanodeRunRequest(
                    frequency_id="1d",
                    asset_category_unique_identifier="CAT",
                    tickers=("BTC/USDT",),
                    asset_class=SPOT_ASSET_CLASS,
                )
            )

    def test_validate_rejects_asset_class_with_asset_category(self) -> None:
        request = OhlcBarsDatanodeRunRequest(
            frequency_id="1d",
            asset_category_unique_identifier="BINANCE__TOP_100_MCAP_SPOT",
            asset_class=SPOT_ASSET_CLASS,
        )

        with self.assertRaisesRegex(ValueError, "not with --asset-category"):
            validate_ohlc_bars_request(request)

    def test_validate_requires_asset_class_with_ticker(self) -> None:
        request = OhlcBarsDatanodeRunRequest(
            frequency_id="1d",
            tickers=("BTC/USDT",),
        )

        with self.assertRaisesRegex(ValueError, "--asset-class is required"):
            validate_ohlc_bars_request(request)

    def test_validate_accepts_supported_ticker_asset_class_choices(self) -> None:
        validate_ohlc_bars_request(
            OhlcBarsDatanodeRunRequest(
                frequency_id="1d",
                tickers=("BTC/USDT",),
                asset_class=USDM_FUTURE_ASSET_CLASS,
            )
        )

    def test_spot_ticker_resolution_uses_ms_markets_assets(self) -> None:
        asset = SimpleNamespace(
            unique_identifier="BTC/USDT__BINANCE",
            uid="asset-uid",
            asset_type="currency_spot",
        )

        with (
            patch(
                "src.cli.bars_datanode.resolve_spot_assets_for_tickers",
                return_value=[asset],
            ) as resolve_spot_mock,
            patch("src.cli.bars_datanode._load_mainsequence_client") as legacy_client_mock,
        ):
            assets = _resolve_assets_for_tickers(
                tickers=("BTC/USDT",),
                asset_class=SPOT_ASSET_CLASS,
            )

        self.assertEqual(assets, [asset])
        resolve_spot_mock.assert_called_once_with(("BTC/USDT",))
        legacy_client_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
