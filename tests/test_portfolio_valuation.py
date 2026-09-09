from __future__ import annotations

import datetime as dt
import unittest
from types import SimpleNamespace

import pandas as pd

from src.portfolios.valuation import (
    PortfolioValuationResolver,
    ValuationMappedPortfoliosDataNode,
)


class PortfolioValuationResolverTests(unittest.TestCase):
    def test_maps_held_spot_asset_to_source_pair_prices_in_memory(self) -> None:
        resolver = PortfolioValuationResolver.from_bindings(
            [
                SimpleNamespace(
                    unique_identifier="ADA__BINANCE",
                    asset_identifier="ADA/USDT__BINANCE",
                )
            ]
        )
        index = pd.MultiIndex.from_tuples(
            [
                (
                    dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
                    "ADA/USDT__BINANCE",
                )
            ],
            names=["time_index", "asset_identifier"],
        )
        source_prices = pd.DataFrame(
            {"close": [1.25], "volume": [1000.0]},
            index=index,
        )

        result = resolver.build_portfolio_valuation_frame(source_prices)

        self.assertEqual(
            list(result.index.get_level_values("asset_identifier")),
            ["ADA__BINANCE"],
        )
        self.assertEqual(result["close"].iloc[0], 1.25)

    def test_required_source_assets_use_source_pairs_for_progress_and_fetch(self) -> None:
        resolver = PortfolioValuationResolver.from_bindings(
            [
                SimpleNamespace(
                    unique_identifier="ADA__BINANCE",
                    asset_identifier="ADA/USDT__BINANCE",
                )
            ]
        )

        self.assertEqual(
            resolver.required_source_asset_identifiers(["ADA__BINANCE"]),
            ["ADA/USDT__BINANCE"],
        )

    def test_valuation_mapped_node_overrides_current_portfolio_hooks(self) -> None:
        self.assertIn(
            "_required_valuation_source_progress_values",
            ValuationMappedPortfoliosDataNode.__dict__,
        )
        self.assertIn(
            "_align_valuation_source_to_index",
            ValuationMappedPortfoliosDataNode.__dict__,
        )
        self.assertNotIn(
            "_required_price_source_progress_values",
            ValuationMappedPortfoliosDataNode.__dict__,
        )
        self.assertNotIn(
            "_interpolate_bars_index",
            ValuationMappedPortfoliosDataNode.__dict__,
        )


if __name__ == "__main__":
    unittest.main()
