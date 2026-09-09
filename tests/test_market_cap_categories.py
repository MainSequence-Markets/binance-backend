from __future__ import annotations

import unittest
import uuid
from types import SimpleNamespace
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
        with patch(
            "src.market_universe.resolve_top_market_cap_usdm_universe",
            return_value=universe,
        ) as resolve_mock, patch(
            "src.market_universe.sync_top_market_cap_futures_asset_category",
        ) as sync_mock, patch(
            "src.registration.top_market_cap._resolve_registered_base_currency_asset_uids",
            side_effect=ValueError(
                "Cannot sync the market-cap AssetCategory because these base currency assets are not registered."
            ),
        ):
            with self.assertRaisesRegex(
                ValueError,
                "base currency assets are not registered",
            ):
                create_top_market_cap_asset_category(
                    TopMarketCapAssetCategoryRequest(
                        asset_class="usdm-future",
                        top_n=10,
                        quote_asset="USDT",
                    )
                )

        resolve_mock.assert_called_once_with(
            top_n=10,
            quote_asset="USDT",
            exclude_stablecoins=True,
            force_refresh_market_cap_state=False,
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
        btc_uid = uuid.uuid4()
        eth_uid = uuid.uuid4()
        category = SimpleNamespace(
            unique_identifier="BINANCE__TOP_10_MCAP",
            category_uid=str(uuid.uuid4()),
            asset_uids=[str(btc_uid), str(eth_uid)],
        )
        emitted_lines: list[str] = []

        with patch(
            "src.market_universe.resolve_top_market_cap_usdm_universe",
            return_value=universe,
        ) as resolve_mock, patch(
            "src.market_universe.sync_top_market_cap_futures_asset_category",
            return_value=category,
        ) as sync_mock, patch(
            "src.registration.top_market_cap._resolve_registered_base_currency_asset_uids",
            return_value=[str(btc_uid), str(eth_uid)],
        ):
            create_top_market_cap_asset_category(
                TopMarketCapAssetCategoryRequest(
                    asset_class="usdm-future",
                    top_n=10,
                    quote_asset="USDT",
                ),
                emit=emitted_lines.append,
            )

        resolve_mock.assert_called_once_with(
            top_n=10,
            quote_asset="USDT",
            exclude_stablecoins=True,
            force_refresh_market_cap_state=False,
        )
        sync_mock.assert_called_once_with(
            top_n=10,
            asset_uids=[str(btc_uid), str(eth_uid)],
        )
        self.assertEqual(emitted_lines[0], "Updated Binance market-cap asset category")
        self.assertIn("BINANCE__TOP_10_MCAP", emitted_lines[1])


if __name__ == "__main__":
    unittest.main()
