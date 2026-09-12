from __future__ import annotations

import unittest

from src.assets.binance_usdm_futures import (
    build_binance_usdm_futures_registration_plan,
)
from src.assets.binance_usdm_futures_source import (
    find_binance_usdm_delivery_symbol,
    find_binance_usdm_perpetual_symbol,
    load_binance_usdm_delivery_symbols,
    load_binance_usdm_perpetual_symbols,
)


def _raw_usdm_symbol(
    symbol: str,
    *,
    contract_type: str,
    base_asset: str,
    quote_asset: str,
    margin_asset: str | None = None,
    status: str = "TRADING",
) -> dict[str, object]:
    return {
        "symbol": symbol,
        "pair": f"{base_asset}{quote_asset}",
        "status": status,
        "contractType": contract_type,
        "baseAsset": base_asset,
        "quoteAsset": quote_asset,
        "marginAsset": margin_asset or quote_asset,
        "deliveryDate": 0,
        "onboardDate": 0,
        "filters": [
            {
                "filterType": "LOT_SIZE",
                "stepSize": "0.001",
            }
        ],
    }


class BinanceUsdmFuturesSourceTests(unittest.TestCase):
    def test_load_usdm_perpetual_symbols_filters_contract_type_and_sorts(self) -> None:
        exchange_info = {
            "symbols": [
                _raw_usdm_symbol(
                    "ETHUSDT",
                    contract_type="PERPETUAL",
                    base_asset="ETH",
                    quote_asset="USDT",
                ),
                _raw_usdm_symbol(
                    "BTCUSDT_260626",
                    contract_type="CURRENT_QUARTER",
                    base_asset="BTC",
                    quote_asset="USDT",
                ),
                _raw_usdm_symbol(
                    "BTCUSDT",
                    contract_type="PERPETUAL",
                    base_asset="BTC",
                    quote_asset="USDT",
                ),
            ]
        }

        symbols = load_binance_usdm_perpetual_symbols(exchange_info)

        self.assertEqual([symbol.symbol for symbol in symbols], ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(symbols[0].display_symbol, "BTC/USDT")
        self.assertEqual(str(symbols[0].quantity_step), "0.001")

    def test_registration_plan_persists_execution_terms(self) -> None:
        exchange_info = {
            "assets": [],
            "symbols": [
                _raw_usdm_symbol(
                    "BTCUSDT",
                    contract_type="PERPETUAL",
                    base_asset="BTC",
                    quote_asset="USDT",
                )
            ],
        }

        plan = build_binance_usdm_futures_registration_plan(
            exchange_info,
            spot_exchange_info={"symbols": []},
        )

        contract = plan.perpetuals[0]
        self.assertEqual(str(contract.contract_size), "1")
        self.assertEqual(str(contract.quantity_step), "0.001")
        self.assertEqual(len(contract.execution_terms_revision), 64)

    def test_perpetual_quantity_step_fails_closed_without_lot_size(self) -> None:
        raw = _raw_usdm_symbol(
            "BTCUSDT",
            contract_type="PERPETUAL",
            base_asset="BTC",
            quote_asset="USDT",
        )
        raw["filters"] = []
        symbol = load_binance_usdm_perpetual_symbols({"symbols": [raw]})[0]

        with self.assertRaisesRegex(ValueError, "LOT_SIZE.stepSize"):
            _ = symbol.quantity_step

    def test_find_usdm_perpetual_symbol_accepts_display_or_binance_symbol(self) -> None:
        exchange_info = {
            "symbols": [
                _raw_usdm_symbol(
                    "BTCUSDT",
                    contract_type="PERPETUAL",
                    base_asset="BTC",
                    quote_asset="USDT",
                )
            ]
        }

        by_display = find_binance_usdm_perpetual_symbol(
            "btc/usdt",
            exchange_info=exchange_info,
        )
        by_binance_symbol = find_binance_usdm_perpetual_symbol(
            "btcusdt",
            exchange_info=exchange_info,
        )

        self.assertEqual(by_display.symbol, "BTCUSDT")
        self.assertEqual(by_binance_symbol.symbol, "BTCUSDT")

    def test_load_usdm_delivery_symbols_filters_trading_delivery_contracts(self) -> None:
        exchange_info = {
            "symbols": [
                _raw_usdm_symbol(
                    "ETHUSDT_260626",
                    contract_type="CURRENT_QUARTER",
                    base_asset="ETH",
                    quote_asset="USDT",
                ),
                _raw_usdm_symbol(
                    "BTCUSDT_260327",
                    contract_type="NEXT_QUARTER",
                    base_asset="BTC",
                    quote_asset="USDT",
                ),
                _raw_usdm_symbol(
                    "BTCUSDT",
                    contract_type="PERPETUAL",
                    base_asset="BTC",
                    quote_asset="USDT",
                ),
                _raw_usdm_symbol(
                    "SOLUSDT_260626",
                    contract_type="CURRENT_QUARTER",
                    base_asset="SOL",
                    quote_asset="USDT",
                    status="PENDING_TRADING",
                ),
            ]
        }

        symbols = load_binance_usdm_delivery_symbols(exchange_info)

        self.assertEqual(
            [symbol.symbol for symbol in symbols],
            ["BTCUSDT_260327", "ETHUSDT_260626"],
        )
        self.assertEqual(symbols[0].display_contract, "BTC/USDT_260327")

    def test_find_usdm_delivery_symbol_accepts_contract_or_binance_symbol(self) -> None:
        exchange_info = {
            "symbols": [
                _raw_usdm_symbol(
                    "BTCUSDT_260626",
                    contract_type="CURRENT_QUARTER",
                    base_asset="BTC",
                    quote_asset="USDT",
                )
            ]
        }

        by_contract = find_binance_usdm_delivery_symbol(
            "btc/usdt_260626",
            exchange_info=exchange_info,
        )
        by_binance_symbol = find_binance_usdm_delivery_symbol(
            "btcusdt_260626",
            exchange_info=exchange_info,
        )

        self.assertEqual(by_contract.symbol, "BTCUSDT_260626")
        self.assertEqual(by_binance_symbol.symbol, "BTCUSDT_260626")


if __name__ == "__main__":
    unittest.main()
