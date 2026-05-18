from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.categories.market_cap import (
    TopMarketCapAssetCategoryRequest,
    create_top_market_cap_asset_category,
)


class MarketCapCategoryTests(unittest.TestCase):
    def test_create_market_cap_category_fails_when_assets_are_missing(self) -> None:
        btc_spot_symbol = SimpleNamespace(display_symbol="BTC/USDT")
        eth_spot_symbol = SimpleNamespace(display_symbol="ETH/USDT")
        btc_future_symbol = SimpleNamespace(
            display_symbol="BTC/USDT",
            base_asset="BTC",
            quote_asset="USDT",
        )
        eth_future_symbol = SimpleNamespace(
            display_symbol="ETH/USDT",
            base_asset="ETH",
            quote_asset="USDT",
        )
        universe = SimpleNamespace(
            selection=SimpleNamespace(
                selected_spot_symbols=[btc_spot_symbol, eth_spot_symbol],
                selected_perpetual_symbols=[btc_future_symbol, eth_future_symbol],
                missing_market_cap_symbols=[],
                missing_top_spot_pairs_without_trading_future=[],
            )
        )
        fake_msc = SimpleNamespace(
            Asset=SimpleNamespace(
                query=lambda **kwargs: [
                    SimpleNamespace(
                        unique_identifier="BTC/USDT__BINANCE_FUTURES",
                        id=11,
                    )
                ]
            )
        )

        with patch(
            "src.market_universe.resolve_top_market_cap_usdm_universe",
            return_value=universe,
        ), patch(
            "src.market_universe.sync_top_market_cap_asset_category",
        ) as sync_mock, patch(
            "src.categories.market_cap._load_mainsequence_client",
            return_value=fake_msc,
        ):
            with self.assertRaisesRegex(
                ValueError,
                "Missing Binance USDM perpetual assets",
            ):
                create_top_market_cap_asset_category(
                    TopMarketCapAssetCategoryRequest(
                        asset_class="usdm-future",
                        top_n=10,
                        quote_asset="USDT",
                    )
                )

        sync_mock.assert_not_called()

    def test_create_market_cap_category_replaces_category_with_registered_assets(self) -> None:
        btc_spot_symbol = SimpleNamespace(display_symbol="BTC/USDT")
        eth_spot_symbol = SimpleNamespace(display_symbol="ETH/USDT")
        btc_future_symbol = SimpleNamespace(
            display_symbol="BTC/USDT",
            base_asset="BTC",
            quote_asset="USDT",
        )
        eth_future_symbol = SimpleNamespace(
            display_symbol="ETH/USDT",
            base_asset="ETH",
            quote_asset="USDT",
        )
        universe = SimpleNamespace(
            selection=SimpleNamespace(
                selected_spot_symbols=[btc_spot_symbol, eth_spot_symbol],
                selected_perpetual_symbols=[btc_future_symbol, eth_future_symbol],
                missing_market_cap_symbols=[],
                missing_top_spot_pairs_without_trading_future=[],
            )
        )
        fake_msc = SimpleNamespace(
            Asset=SimpleNamespace(
                query=lambda **kwargs: [
                    SimpleNamespace(
                        unique_identifier="BTC/USDT__BINANCE_FUTURES",
                        id=11,
                    ),
                    SimpleNamespace(
                        unique_identifier="ETH/USDT__BINANCE_FUTURES",
                        id=22,
                    ),
                ]
            )
        )
        category = SimpleNamespace(
            unique_identifier="BINANCE__TOP_10_MCAP_USDM_FUTURE__USDT",
            asset_ids=[11, 22],
        )
        emitted_lines: list[str] = []

        with patch(
            "src.market_universe.resolve_top_market_cap_usdm_universe",
            return_value=universe,
        ), patch(
            "src.market_universe.sync_top_market_cap_asset_category",
            return_value=category,
        ) as sync_mock, patch(
            "src.categories.market_cap._load_mainsequence_client",
            return_value=fake_msc,
        ):
            create_top_market_cap_asset_category(
                TopMarketCapAssetCategoryRequest(
                    asset_class="usdm-future",
                    top_n=10,
                    quote_asset="USDT",
                ),
                emit=emitted_lines.append,
            )

        sync_mock.assert_called_once_with(
            top_n=10,
            asset_type="usdm-future",
            quote_asset="USDT",
            asset_ids=[11, 22],
        )
        self.assertEqual(emitted_lines[0], "Updated Binance market-cap futures asset category")
        self.assertIn("BINANCE__TOP_10_MCAP_USDM_FUTURE__USDT", emitted_lines[1])


if __name__ == "__main__":
    unittest.main()
