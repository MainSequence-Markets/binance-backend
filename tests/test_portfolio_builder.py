from __future__ import annotations

import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd

from src.portfolios import builder
from src.portfolios.config import (
    build_portfolio_index_unique_identifier,
    build_published_index_unique_identifier,
)
from src.portfolios.execution import ConfigurationPortfolio


def _asset_frame() -> pd.DataFrame:
    index = pd.MultiIndex.from_tuples(
        [(dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc), "BTC/USDT__BINANCE")],
        names=["time_index", "asset_identifier"],
    )
    return pd.DataFrame({"close": [1.0]}, index=index)


class PortfolioBuilderHelperTests(unittest.TestCase):
    def test_a_run_uses_the_portfolio_of_its_configuration(self) -> None:
        # ms-markets names a portfolio by the hash of its configuration unless told otherwise.
        portfolio = SimpleNamespace(uid="portfolio-uid")
        resolver = ConfigurationPortfolio(
            "portfolio-a", "calendar-uid", published_index_uid="index-uid"
        )

        with patch("msm.api.portfolios.Portfolio.upsert", return_value=portfolio) as upsert:
            resolved = resolver.get_or_create_from_configuration_hash(
                portfolio_configuration_hash="hash-a", portfolio_configuration={}
            )

        self.assertIs(resolved, portfolio)
        upsert.assert_called_once_with(
            unique_identifier="portfolio-a",
            calendar_uid="calendar-uid",
            published_index_uid="index-uid",
        )

    def test_the_signal_starts_once_every_asset_has_a_price(self) -> None:
        first_bars = {
            "BTC/USDT__BINANCE": dt.datetime(2020, 1, 1, tzinfo=dt.UTC),
            "ETH/USDT__BINANCE": dt.datetime(2021, 6, 1, tzinfo=dt.UTC),
        }
        source = SimpleNamespace(
            output_metadata=SimpleNamespace(
                get_data_updates=lambda: SimpleNamespace(index_min=first_bars)
            )
        )

        self.assertEqual(
            builder._signal_start(source, list(first_bars)), pd.Timestamp("2021-06-01T00:00:00Z")
        )
        with self.assertRaisesRegex(ValueError, "SOL/USDT__BINANCE"):
            builder._signal_start(source, ["BTC/USDT__BINANCE", "SOL/USDT__BINANCE"])

    def test_a_portfolio_has_one_quote_asset(self) -> None:
        def binding(quote: str) -> SimpleNamespace:
            return SimpleNamespace(quote_asset_unique_identifier=quote)

        self.assertEqual(
            builder._portfolio_quote_asset([binding("USDT__BINANCE")] * 2), "USDT__BINANCE"
        )
        with self.assertRaisesRegex(ValueError, "one quote Asset"):
            builder._portfolio_quote_asset([binding("USDT__BINANCE"), binding("USDC__BINANCE")])

    def test_a_publication_is_summarized_by_what_it_wrote(self) -> None:
        self.assertEqual(builder._publication_summary(None), "nothing new")
        self.assertEqual(
            builder._publication_summary(
                SimpleNamespace(written=1200, last_time="2026-01-02T00:00:00Z")
            ),
            "1,200 new rows, through 2026-01-02T00:00:00Z",
        )

    def test_legacy_portfolio_index_identifier_is_published_index_alias(self) -> None:
        category_identifier = "BINANCE__TOP_20_MCAP"

        self.assertEqual(
            build_portfolio_index_unique_identifier(category_identifier),
            build_published_index_unique_identifier(category_identifier),
        )

    def test_normalize_market_cap_portfolio_frequency_accepts_only_daily(
        self,
    ) -> None:
        self.assertEqual(builder.normalize_market_cap_portfolio_frequency("1D"), "1d")

        with self.assertRaisesRegex(ValueError, "supports only '1d'"):
            builder.normalize_market_cap_portfolio_frequency("4h")

    def test_build_source_bars_node_attaches_without_running_dependency(self) -> None:
        fake_storage = object()
        fake_node = MagicMock()
        fake_node.get_asset_list.return_value = ["BTC/USDT__BINANCE"]
        fake_node.run.return_value = (False, _asset_frame())
        emitted: list[str] = []

        with (
            patch("src.assets.msm_runtime.attach_bars_runtime") as attach_runtime,
            patch(
                "src.data_nodes.binance_bars_storage.trade_time_bars_storage",
                return_value=fake_storage,
            ) as storage_factory,
            patch(
                "src.portfolios.builder.BinanceTradeTimeBarsNode",
                return_value=fake_node,
            ) as node_factory,
        ):
            result = builder._build_source_bars_node(
                asset_identifiers=["BTC/USDT__BINANCE"],
                frequency_id="1d",
                namespace=None,
                emit=emitted.append,
            )

        storage_factory.assert_called_once_with("1d")
        attach_runtime.assert_called_once_with([fake_storage], include_futures_scope=False)
        fake_node.get_asset_list.assert_called_once_with()
        self.assertEqual(
            node_factory.call_args.kwargs["config"].asset_list,
            ["BTC/USDT__BINANCE"],
        )
        fake_node.run.assert_not_called()
        self.assertIs(result, fake_node)
        self.assertTrue(any("source bars scope resolved" in line for line in emitted))

    def test_build_source_bars_node_attaches_futures_scope_for_futures_assets(
        self,
    ) -> None:
        fake_storage = object()
        fake_node = MagicMock()
        fake_node.get_asset_list.return_value = ["BTC/USDT__BINANCE_FUTURES"]
        fake_node.run.return_value = (False, pd.DataFrame())

        with (
            patch("src.assets.msm_runtime.attach_bars_runtime") as attach_runtime,
            patch(
                "src.data_nodes.binance_bars_storage.trade_time_bars_storage",
                return_value=fake_storage,
            ),
            patch(
                "src.portfolios.builder.BinanceTradeTimeBarsNode",
                return_value=fake_node,
            ),
        ):
            builder._build_source_bars_node(
                asset_identifiers=["BTC/USDT__BINANCE_FUTURES"],
                frequency_id="1d",
                namespace=None,
                emit=None,
            )

        attach_runtime.assert_called_once_with([fake_storage], include_futures_scope=True)

    def test_market_cap_base_assets_resolve_to_quote_spot_price_assets(self) -> None:
        scope = builder._source_price_asset_identifiers_for_market_cap_assets(
            ["BTC__BINANCE", "ETH__BINANCE"],
            quote_asset="USDT",
        )

        self.assertEqual(scope, ["BTC/USDT__BINANCE", "ETH/USDT__BINANCE"])

    def test_market_cap_signal_scope_uses_held_assets_and_base_currency_reference(
        self,
    ) -> None:
        bindings = [
            builder.PortfolioMarketCapAssetBinding(
                asset_identifier="BTC/USDT__BINANCE",
                unique_identifier="BTC__BINANCE",
                base_asset_unique_identifier="BTC__BINANCE",
                quote_asset_unique_identifier="USDT__BINANCE",
                spot_reference_asset_unique_identifier="BTC__BINANCE",
            ),
            builder.PortfolioMarketCapAssetBinding(
                asset_identifier="ETH/USDT__BINANCE_FUTURES",
                unique_identifier="ETH/USDT__BINANCE_FUTURES",
                base_asset_unique_identifier="ETH__BINANCE",
                quote_asset_unique_identifier="USDT__BINANCE",
                spot_reference_asset_unique_identifier="ETH__BINANCE",
            ),
        ]
        scope = builder._market_cap_signal_asset_scope(bindings)

        self.assertEqual(
            [item.model_dump() for item in scope],
            [
                {
                    "asset_identifier": "BTC__BINANCE",
                    "spot_reference_asset_unique_identifier": "BTC__BINANCE",
                },
                {
                    "asset_identifier": "ETH/USDT__BINANCE_FUTURES",
                    "spot_reference_asset_unique_identifier": "ETH__BINANCE",
                },
            ],
        )

    def test_resolve_market_cap_bindings_uses_sidecar_base_and_quote_properties(
        self,
    ) -> None:
        lookup = SimpleNamespace(
            by_asset_unique_identifier={
                "BTC/USDT__BINANCE": SimpleNamespace(
                    base_asset_unique_identifier="BTC__BINANCE",
                    quote_asset_unique_identifier="USDT__BINANCE",
                )
            }
        )

        with patch(
            "src.assets.binance_asset_characteristics.load_binance_asset_characteristics_lookup",
            return_value=lookup,
        ) as load_lookup:
            bindings = builder._resolve_portfolio_market_cap_bindings(["BTC/USDT__BINANCE"])

        load_lookup.assert_called_once_with(asset_unique_identifiers=["BTC/USDT__BINANCE"])
        self.assertEqual(bindings[0].unique_identifier, "BTC__BINANCE")
        self.assertEqual(bindings[0].asset_identifier, "BTC/USDT__BINANCE")
        self.assertEqual(
            bindings[0].spot_reference_asset_unique_identifier,
            "BTC__BINANCE",
        )
        self.assertEqual(bindings[0].quote_asset_unique_identifier, "USDT__BINANCE")

    def test_resolve_market_cap_bindings_fails_without_sidecar_row(self) -> None:
        lookup = SimpleNamespace(by_asset_unique_identifier={})

        with (
            patch(
                "src.assets.binance_asset_characteristics.load_binance_asset_characteristics_lookup",
                return_value=lookup,
            ),
            self.assertRaisesRegex(
                RuntimeError,
                "Missing BinanceAssetCharacteristics rows",
            ),
        ):
            builder._resolve_portfolio_market_cap_bindings(["BTC/USDT__BINANCE"])

    def test_resolve_market_cap_bindings_fails_without_base_or_quote_property(
        self,
    ) -> None:
        lookup = SimpleNamespace(
            by_asset_unique_identifier={
                "BTC/USDT__BINANCE": SimpleNamespace(
                    base_asset_unique_identifier="BTC__BINANCE",
                    quote_asset_unique_identifier=None,
                )
            }
        )

        with (
            patch(
                "src.assets.binance_asset_characteristics.load_binance_asset_characteristics_lookup",
                return_value=lookup,
            ),
            self.assertRaisesRegex(
                RuntimeError,
                "missing base/quote asset properties",
            ),
        ):
            builder._resolve_portfolio_market_cap_bindings(["BTC/USDT__BINANCE"])

    def test_market_cap_config_accepts_current_asset_list_contract(self) -> None:
        from msm.time_index.assets.asset_indexed import AssetIndexedUpdater
        from msm_portfolios.configuration import MarketsTimeSeries
        from msm_portfolios.contrib.signals.market_cap import MarketCapConfig

        scope = builder._market_cap_signal_asset_scope(
            [
                builder.PortfolioMarketCapAssetBinding(
                    asset_identifier="BTC/USDT__BINANCE",
                    unique_identifier="BTC__BINANCE",
                    base_asset_unique_identifier="BTC__BINANCE",
                    quote_asset_unique_identifier="USDT__BINANCE",
                    spot_reference_asset_unique_identifier="BTC__BINANCE",
                )
            ]
        )
        config = MarketCapConfig(
            asset_list=scope,
            market_cap_time_series=MarketsTimeSeries(
                unique_identifier=builder._market_cap_time_series_identifier()
            ),
            volatility_control_configuration=None,
            source_frequency="1d",
            num_top_assets=20,
        )

        self.assertEqual(config.asset_list, scope)
        self.assertEqual(
            AssetIndexedUpdater.asset_unique_identifiers(config.asset_list),
            ["BTC__BINANCE"],
        )

    def test_market_cap_time_series_identifier_uses_registered_storage_identifier(
        self,
    ) -> None:
        with patch.object(
            builder.BinanceMarketCapStorage,
            "metatable_identifier",
            return_value="project.namespace.BinanceMarketCapTS",
        ):
            self.assertEqual(
                builder._market_cap_time_series_identifier(),
                "project.namespace.BinanceMarketCapTS",
            )

    def test_attach_market_cap_source_sets_signal_dependency_cache(self) -> None:
        signal = MagicMock()
        market_cap_node = MagicMock()

        result = builder._attach_market_cap_source(signal, market_cap_node)

        self.assertIs(result, signal)
        self.assertIs(signal._historical_market_cap_ts, market_cap_node)


if __name__ == "__main__":
    unittest.main()
