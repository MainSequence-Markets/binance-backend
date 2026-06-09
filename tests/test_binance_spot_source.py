from __future__ import annotations

import unittest

from src.assets.binance_spot_source import (
    find_binance_spot_symbol,
    load_binance_spot_symbols,
    select_top_market_cap_spot_symbols,
)


def _raw_spot_symbol(
    symbol: str,
    *,
    base_asset: str,
    quote_asset: str,
    permissions: list[str] | None = None,
    permission_sets: list[list[str]] | None = None,
) -> dict[str, object]:
    return {
        "symbol": symbol,
        "status": "TRADING",
        "baseAsset": base_asset,
        "quoteAsset": quote_asset,
        "baseAssetPrecision": 8,
        "quoteAssetPrecision": 8,
        "isSpotTradingAllowed": True,
        "isMarginTradingAllowed": False,
        "permissions": permissions or [],
        "permissionSets": permission_sets or [],
    }


class BinanceSpotSourceTests(unittest.TestCase):
    def test_load_spot_symbols_filters_permissions_and_sorts(self) -> None:
        exchange_info = {
            "symbols": [
                _raw_spot_symbol(
                    "ETHUSDT",
                    base_asset="ETH",
                    quote_asset="USDT",
                    permission_sets=[["SPOT"]],
                ),
                _raw_spot_symbol(
                    "BTCUSDT",
                    base_asset="BTC",
                    quote_asset="USDT",
                    permissions=["SPOT"],
                ),
                _raw_spot_symbol(
                    "BTCUSDC",
                    base_asset="BTC",
                    quote_asset="USDC",
                    permissions=["MARGIN"],
                ),
            ]
        }

        symbols = load_binance_spot_symbols(exchange_info)

        self.assertEqual([symbol.symbol for symbol in symbols], ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(symbols[0].display_symbol, "BTC/USDT")

    def test_find_spot_symbol_accepts_display_or_binance_symbol(self) -> None:
        exchange_info = {
            "symbols": [
                _raw_spot_symbol(
                    "BTCUSDT",
                    base_asset="BTC",
                    quote_asset="USDT",
                    permissions=["SPOT"],
                )
            ]
        }

        by_display = find_binance_spot_symbol("btc/usdt", exchange_info=exchange_info)
        by_binance_symbol = find_binance_spot_symbol("btcusdt", exchange_info=exchange_info)

        self.assertEqual(by_display.symbol, "BTCUSDT")
        self.assertEqual(by_binance_symbol.symbol, "BTCUSDT")

    def test_find_spot_symbol_raises_when_missing(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "Binance SPOT symbol 'ETH/USDT' was not found in exchangeInfo",
        ):
            find_binance_spot_symbol("ETH/USDT", exchange_info={"symbols": []})

    def test_select_top_market_cap_spot_symbols_preserves_rank_order(self) -> None:
        symbols = load_binance_spot_symbols(
            {
                "symbols": [
                    _raw_spot_symbol(
                        "ETHUSDT",
                        base_asset="ETH",
                        quote_asset="USDT",
                        permissions=["SPOT"],
                    ),
                    _raw_spot_symbol(
                        "BTCUSDT",
                        base_asset="BTC",
                        quote_asset="USDT",
                        permissions=["SPOT"],
                    ),
                    _raw_spot_symbol(
                        "BNBUSDC",
                        base_asset="BNB",
                        quote_asset="USDC",
                        permissions=["SPOT"],
                    ),
                ]
            }
        )

        selected = select_top_market_cap_spot_symbols(
            symbols,
            quote_asset="USDT",
            market_cap_rank_by_symbol={"BTC": 1, "ETH": 2, "BNB": 3},
        )

        self.assertEqual([symbol.symbol for symbol in selected], ["BTCUSDT", "ETHUSDT"])

    def test_select_top_market_cap_spot_symbols_excludes_stablecoins_by_default(self) -> None:
        symbols = load_binance_spot_symbols(
            {
                "symbols": [
                    _raw_spot_symbol(
                        "USDCUSDT",
                        base_asset="USDC",
                        quote_asset="USDT",
                        permissions=["SPOT"],
                    ),
                    _raw_spot_symbol(
                        "BTCUSDT",
                        base_asset="BTC",
                        quote_asset="USDT",
                        permissions=["SPOT"],
                    ),
                ]
            }
        )

        selected = select_top_market_cap_spot_symbols(
            symbols,
            quote_asset="USDT",
            market_cap_rank_by_symbol={"USDC": 1, "BTC": 2},
        )
        selected_with_stables = select_top_market_cap_spot_symbols(
            symbols,
            quote_asset="USDT",
            market_cap_rank_by_symbol={"USDC": 1, "BTC": 2},
            exclude_stablecoins=False,
        )

        self.assertEqual([symbol.symbol for symbol in selected], ["BTCUSDT"])
        self.assertEqual(
            [symbol.symbol for symbol in selected_with_stables],
            ["USDCUSDT", "BTCUSDT"],
        )


if __name__ == "__main__":
    unittest.main()
