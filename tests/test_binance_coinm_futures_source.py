from __future__ import annotations

import unittest

from src.assets.binance_coinm_futures_source import (
    find_binance_coinm_symbol,
    load_binance_coinm_symbols,
)


def _raw_coinm_symbol(
    symbol: str,
    *,
    contract_type: str,
    base_asset: str,
    quote_asset: str,
    contract_status: str = "TRADING",
) -> dict[str, object]:
    return {
        "symbol": symbol,
        "pair": f"{base_asset}{quote_asset}",
        "contractType": contract_type,
        "contractStatus": contract_status,
        "baseAsset": base_asset,
        "quoteAsset": quote_asset,
        "marginAsset": base_asset,
        "deliveryDate": 0,
        "onboardDate": 0,
        "contractSize": 100.0,
    }


class BinanceCoinmFuturesSourceTests(unittest.TestCase):
    def test_load_coinm_symbols_filters_supported_contracts_and_sorts(self) -> None:
        exchange_info = {
            "symbols": [
                _raw_coinm_symbol(
                    "ETHUSD_PERP",
                    contract_type="PERPETUAL",
                    base_asset="ETH",
                    quote_asset="USD",
                ),
                _raw_coinm_symbol(
                    "BTCUSD_260626",
                    contract_type="CURRENT_QUARTER",
                    base_asset="BTC",
                    quote_asset="USD",
                ),
                _raw_coinm_symbol(
                    "SOLUSD_260626",
                    contract_type="CURRENT_QUARTER",
                    base_asset="SOL",
                    quote_asset="USD",
                    contract_status="PENDING_TRADING",
                ),
            ]
        }

        symbols = load_binance_coinm_symbols(exchange_info)

        self.assertEqual([symbol.symbol for symbol in symbols], ["BTCUSD_260626", "ETHUSD_PERP"])
        self.assertEqual(symbols[0].display_contract, "BTC/USD_260626")

    def test_find_coinm_symbol_accepts_contract_or_binance_symbol(self) -> None:
        exchange_info = {
            "symbols": [
                _raw_coinm_symbol(
                    "BTCUSD_PERP",
                    contract_type="PERPETUAL",
                    base_asset="BTC",
                    quote_asset="USD",
                )
            ]
        }

        by_contract = find_binance_coinm_symbol(
            "btc/usd_perp",
            exchange_info=exchange_info,
        )
        by_binance_symbol = find_binance_coinm_symbol(
            "btcusd_perp",
            exchange_info=exchange_info,
        )

        self.assertEqual(by_contract.symbol, "BTCUSD_PERP")
        self.assertEqual(by_binance_symbol.symbol, "BTCUSD_PERP")


if __name__ == "__main__":
    unittest.main()
