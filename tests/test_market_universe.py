from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch

from src.extractors.market_cap import MarketCapEntry
from src.market_universe import (
    STABLE_COINS_SYMBOLS,
    build_top_market_cap_asset_category_unique_identifier,
    is_stablecoin_symbol,
    select_top_market_cap_spot_symbols,
    select_top_market_cap_usdm_perpetual_symbols,
    sync_top_market_cap_futures_asset_category,
    sync_top_market_cap_spot_asset_category,
)


class MarketUniverseTests(unittest.TestCase):
    def test_build_top_market_cap_asset_category_uid_is_market_cap_only(self) -> None:
        unique_identifier = build_top_market_cap_asset_category_unique_identifier(
            top_n=10,
        )

        self.assertEqual(
            unique_identifier,
            "BINANCE__TOP_10_MCAP",
        )

    def test_stablecoin_symbols_include_current_binance_stables(self) -> None:
        self.assertGreaterEqual(
            STABLE_COINS_SYMBOLS,
            {"USDT", "USDC", "USDS", "USD1", "USDE"},
        )
        self.assertTrue(is_stablecoin_symbol("usde"))

    def test_select_top_market_cap_spot_symbols_excludes_quote_asset_base(self) -> None:
        market_cap_entries = [
            MarketCapEntry(
                rank=1,
                symbol="USDT",
                asset_name="Tether",
                selected_pair="USDTUSDC",
                quote_asset="USDC",
                price_usd=Decimal("1"),
                circulating_supply=Decimal("1"),
                market_cap_usd=Decimal("1"),
            ),
            MarketCapEntry(
                rank=2,
                symbol="BTC",
                asset_name="Bitcoin",
                selected_pair="BTCUSDT",
                quote_asset="USDT",
                price_usd=Decimal("70000"),
                circulating_supply=Decimal("19000000"),
                market_cap_usd=Decimal("1330000000000"),
            ),
        ]
        btc_spot_symbol = SimpleNamespace(
            base_asset="BTC",
            quote_asset="USDT",
            display_symbol="BTC/USDT",
        )
        usdt_spot_symbol = SimpleNamespace(
            base_asset="USDT",
            quote_asset="USDT",
            display_symbol="USDT/USDT",
        )

        with patch(
            "src.market_universe.load_binance_spot_symbols",
            return_value=[btc_spot_symbol, usdt_spot_symbol],
        ):
            selection = select_top_market_cap_spot_symbols(
                market_cap_entries=market_cap_entries,
                quote_asset="USDT",
                spot_exchange_info={},
            )

        self.assertEqual(selection.selected_symbols, [btc_spot_symbol])
        self.assertEqual(selection.missing_market_cap_symbols, [])

    def test_select_top_market_cap_spot_symbols_excludes_stablecoins_and_backfills(self) -> None:
        market_cap_entries = [
            MarketCapEntry(
                rank=1,
                symbol="USDT",
                asset_name="Tether",
                selected_pair="USDTUSDC",
                quote_asset="USDC",
                price_usd=Decimal("1"),
                circulating_supply=Decimal("1"),
                market_cap_usd=Decimal("1"),
            ),
            MarketCapEntry(
                rank=2,
                symbol="USDC",
                asset_name="USD Coin",
                selected_pair="USDCUSDT",
                quote_asset="USDT",
                price_usd=Decimal("1"),
                circulating_supply=Decimal("1"),
                market_cap_usd=Decimal("1"),
            ),
            MarketCapEntry(
                rank=3,
                symbol="BTC",
                asset_name="Bitcoin",
                selected_pair="BTCUSDT",
                quote_asset="USDT",
                price_usd=Decimal("70000"),
                circulating_supply=Decimal("19000000"),
                market_cap_usd=Decimal("1330000000000"),
            ),
            MarketCapEntry(
                rank=4,
                symbol="ETH",
                asset_name="Ethereum",
                selected_pair="ETHUSDT",
                quote_asset="USDT",
                price_usd=Decimal("3500"),
                circulating_supply=Decimal("120000000"),
                market_cap_usd=Decimal("420000000000"),
            ),
        ]
        usdc_spot_symbol = SimpleNamespace(
            base_asset="USDC",
            quote_asset="USDT",
            display_symbol="USDC/USDT",
        )
        btc_spot_symbol = SimpleNamespace(
            base_asset="BTC",
            quote_asset="USDT",
            display_symbol="BTC/USDT",
        )
        eth_spot_symbol = SimpleNamespace(
            base_asset="ETH",
            quote_asset="USDT",
            display_symbol="ETH/USDT",
        )

        with patch(
            "src.market_universe.load_binance_spot_symbols",
            return_value=[usdc_spot_symbol, btc_spot_symbol, eth_spot_symbol],
        ):
            selection = select_top_market_cap_spot_symbols(
                market_cap_entries=market_cap_entries,
                quote_asset="USDT",
                spot_exchange_info={},
                top_n=2,
            )

        self.assertEqual(selection.selected_symbols, [btc_spot_symbol, eth_spot_symbol])
        self.assertEqual(selection.missing_market_cap_symbols, [])

    def test_select_top_market_cap_spot_symbols_can_include_stablecoins(self) -> None:
        market_cap_entries = [
            MarketCapEntry(
                rank=1,
                symbol="USDT",
                asset_name="Tether",
                selected_pair="USDTUSDC",
                quote_asset="USDC",
                price_usd=Decimal("1"),
                circulating_supply=Decimal("1"),
                market_cap_usd=Decimal("1"),
            ),
            MarketCapEntry(
                rank=2,
                symbol="USDC",
                asset_name="USD Coin",
                selected_pair="USDCUSDT",
                quote_asset="USDT",
                price_usd=Decimal("1"),
                circulating_supply=Decimal("1"),
                market_cap_usd=Decimal("1"),
            ),
            MarketCapEntry(
                rank=3,
                symbol="BTC",
                asset_name="Bitcoin",
                selected_pair="BTCUSDT",
                quote_asset="USDT",
                price_usd=Decimal("70000"),
                circulating_supply=Decimal("19000000"),
                market_cap_usd=Decimal("1330000000000"),
            ),
        ]
        usdc_spot_symbol = SimpleNamespace(
            base_asset="USDC",
            quote_asset="USDT",
            display_symbol="USDC/USDT",
        )
        btc_spot_symbol = SimpleNamespace(
            base_asset="BTC",
            quote_asset="USDT",
            display_symbol="BTC/USDT",
        )

        with patch(
            "src.market_universe.load_binance_spot_symbols",
            return_value=[btc_spot_symbol, usdc_spot_symbol],
        ):
            selection = select_top_market_cap_spot_symbols(
                market_cap_entries=market_cap_entries,
                quote_asset="USDT",
                spot_exchange_info={},
                top_n=2,
                exclude_stablecoins=False,
            )

        self.assertEqual(selection.selected_symbols, [usdc_spot_symbol, btc_spot_symbol])
        self.assertEqual(selection.missing_market_cap_symbols, [])

    def test_sync_top_market_cap_spot_asset_category_replaces_uuid_memberships(self) -> None:
        category_uid = uuid.uuid4()
        replace_membership_calls: list[dict[str, object]] = []

        with (
            patch("src.assets.create_spot_markets_runtime"),
            patch(
                "msm.api.assets.AssetCategory.upsert",
                return_value=SimpleNamespace(
                    uid=category_uid,
                    unique_identifier="BINANCE__TOP_2_MCAP",
                    display_name="BINANCE__TOP_2_MCAP",
                ),
            ) as upsert,
            patch(
                "msm.api.assets.AssetCategory.replace_memberships",
                side_effect=lambda **kwargs: replace_membership_calls.append(kwargs)
                or [
                    SimpleNamespace(asset_uid="asset-btc"),
                    SimpleNamespace(asset_uid="asset-eth"),
                ],
            ),
        ):
            result = sync_top_market_cap_spot_asset_category(
                top_n=2,
                asset_uids=["asset-btc", "asset-eth", "asset-btc"],
            )

        self.assertEqual(
            replace_membership_calls,
            [
                {
                    "category_uid": category_uid,
                    "asset_uids": ["asset-btc", "asset-eth"],
                }
            ],
        )
        self.assertEqual(result.asset_uids, ["asset-btc", "asset-eth"])
        self.assertEqual(result.category_uid, str(category_uid))
        upsert.assert_called_once()
        self.assertEqual(upsert.call_args.kwargs["unique_identifier"], "BINANCE__TOP_2_MCAP")

    def test_sync_top_market_cap_futures_asset_category_replaces_uuid_memberships(self) -> None:
        category_uid = uuid.uuid4()
        replace_membership_calls: list[dict[str, object]] = []

        with (
            patch("src.assets.create_futures_markets_runtime"),
            patch(
                "msm.api.assets.AssetCategory.upsert",
                return_value=SimpleNamespace(
                    uid=category_uid,
                    unique_identifier="BINANCE__TOP_2_MCAP",
                    display_name="BINANCE__TOP_2_MCAP",
                ),
            ) as upsert,
            patch(
                "msm.api.assets.AssetCategory.replace_memberships",
                side_effect=lambda **kwargs: replace_membership_calls.append(kwargs)
                or [
                    SimpleNamespace(asset_uid="asset-btc"),
                    SimpleNamespace(asset_uid="asset-eth"),
                ],
            ),
        ):
            result = sync_top_market_cap_futures_asset_category(
                top_n=2,
                asset_uids=["asset-btc", "asset-eth", "asset-btc"],
            )

        self.assertEqual(
            replace_membership_calls,
            [
                {
                    "category_uid": category_uid,
                    "asset_uids": ["asset-btc", "asset-eth"],
                }
            ],
        )
        self.assertEqual(result.asset_uids, ["asset-btc", "asset-eth"])
        self.assertEqual(result.category_uid, str(category_uid))
        upsert.assert_called_once()
        self.assertEqual(upsert.call_args.kwargs["unique_identifier"], "BINANCE__TOP_2_MCAP")

    def test_sync_top_market_cap_asset_category_rejects_empty_memberships(self) -> None:
        with (
            patch("src.assets.create_spot_markets_runtime"),
            patch("msm.api.assets.AssetCategory.upsert") as upsert,
            patch("msm.api.assets.AssetCategory.replace_memberships") as replace,
        ):
            with self.assertRaisesRegex(ValueError, "no base asset UUIDs"):
                sync_top_market_cap_spot_asset_category(top_n=2, asset_uids=[])

        upsert.assert_not_called()
        replace.assert_not_called()

    def test_sync_top_market_cap_asset_category_fails_on_missing_membership(self) -> None:
        category_uid = uuid.uuid4()

        with (
            patch("src.assets.create_spot_markets_runtime"),
            patch(
                "msm.api.assets.AssetCategory.upsert",
                return_value=SimpleNamespace(
                    uid=category_uid,
                    unique_identifier="BINANCE__TOP_2_MCAP",
                    display_name="BINANCE__TOP_2_MCAP",
                ),
            ),
            patch(
                "msm.api.assets.AssetCategory.replace_memberships",
                return_value=[SimpleNamespace(asset_uid="asset-btc")],
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "membership replacement"):
                sync_top_market_cap_spot_asset_category(
                    top_n=2,
                    asset_uids=["asset-btc", "asset-eth"],
                )

    def test_select_top_market_cap_usdm_symbols_preserves_quote_filter_and_missing_pairs(self) -> None:
        market_cap_entries = [
            MarketCapEntry(
                rank=1,
                symbol="BTC",
                asset_name="Bitcoin",
                selected_pair="BTCUSDT",
                quote_asset="USDT",
                price_usd=Decimal("70000"),
                circulating_supply=Decimal("19000000"),
                market_cap_usd=Decimal("1330000000000"),
            ),
            MarketCapEntry(
                rank=2,
                symbol="ETH",
                asset_name="Ethereum",
                selected_pair="ETHUSDT",
                quote_asset="USDT",
                price_usd=Decimal("3500"),
                circulating_supply=Decimal("120000000"),
                market_cap_usd=Decimal("420000000000"),
            ),
        ]
        btc_spot_symbol = SimpleNamespace(
            base_asset="BTC",
            quote_asset="USDT",
            display_symbol="BTC/USDT",
        )
        eth_spot_symbol = SimpleNamespace(
            base_asset="ETH",
            quote_asset="USDT",
            display_symbol="ETH/USDT",
        )
        btc_future_symbol = SimpleNamespace(
            base_asset="BTC",
            quote_asset="USDT",
            status="TRADING",
            display_symbol="BTC/USDT",
        )
        ignored_quote_symbol = SimpleNamespace(
            base_asset="ETH",
            quote_asset="USDC",
            status="TRADING",
            display_symbol="ETH/USDC",
        )

        with (
            patch(
                "src.market_universe.load_binance_spot_symbols",
                return_value=[btc_spot_symbol, eth_spot_symbol],
            ),
            patch(
                "src.market_universe.load_binance_usdm_perpetual_symbols",
                return_value=[ignored_quote_symbol, btc_future_symbol],
            ),
        ):
            selection = select_top_market_cap_usdm_perpetual_symbols(
                market_cap_entries=market_cap_entries,
                quote_asset="USDT",
                spot_exchange_info={},
                futures_exchange_info={},
            )

        self.assertEqual(selection.selected_perpetual_symbols, [btc_future_symbol])
        self.assertEqual(
            selection.missing_top_spot_pairs_without_trading_future,
            ["ETH/USDT"],
        )


if __name__ == "__main__":
    unittest.main()
