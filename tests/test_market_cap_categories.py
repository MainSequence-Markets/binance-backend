from __future__ import annotations

from types import SimpleNamespace
import unittest
import uuid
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
            "src.categories.market_cap.resolve_registered_futures_assets_by_unique_identifier",
            side_effect=ValueError(
                "The futures category can only reference registered ms-markets Future assets."
            ),
        ):
            with self.assertRaisesRegex(
                ValueError,
                "registered ms-markets Future assets",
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
        registered_assets = {
            "BTC/USDT__BINANCE_FUTURES": SimpleNamespace(
                unique_identifier="BTC/USDT__BINANCE_FUTURES",
                uid=btc_uid,
            ),
            "ETH/USDT__BINANCE_FUTURES": SimpleNamespace(
                unique_identifier="ETH/USDT__BINANCE_FUTURES",
                uid=eth_uid,
            ),
        }
        category = SimpleNamespace(
            unique_identifier="BINANCE__TOP_10_MCAP_USDM_FUTURE__USDT",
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
            "src.categories.market_cap.resolve_registered_futures_assets_by_unique_identifier",
            return_value=registered_assets,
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
            asset_type="usdm-future",
            quote_asset="USDT",
            asset_uids=[str(btc_uid), str(eth_uid)],
        )
        self.assertEqual(emitted_lines[0], "Updated Binance market-cap futures asset category")
        self.assertIn("BINANCE__TOP_10_MCAP_USDM_FUTURE__USDT", emitted_lines[1])


if __name__ == "__main__":
    unittest.main()
