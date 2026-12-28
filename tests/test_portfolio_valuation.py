from __future__ import annotations

import unittest
from types import SimpleNamespace

from binance_connectors.portfolios.valuation import PortfolioValuationResolver


def _resolver() -> PortfolioValuationResolver:
    return PortfolioValuationResolver.from_bindings(
        [
            SimpleNamespace(
                unique_identifier="ADA__BINANCE",
                asset_identifier="ADA/USDT__BINANCE",
            )
        ]
    )


class PortfolioValuationResolverTests(unittest.TestCase):
    def test_required_source_assets_are_the_source_pairs(self) -> None:
        self.assertEqual(
            _resolver().required_source_asset_identifiers(["ADA__BINANCE"]),
            ["ADA/USDT__BINANCE"],
        )

    def test_the_held_asset_prices_take_the_pair_of_each_held_asset(self) -> None:
        self.assertEqual(
            _resolver().price_asset_by_held_asset, {"ADA__BINANCE": "ADA/USDT__BINANCE"}
        )

    def test_a_held_asset_without_a_pair_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "SOL__BINANCE"):
            _resolver().required_source_asset_identifiers(["SOL__BINANCE"])


if __name__ == "__main__":
    unittest.main()
