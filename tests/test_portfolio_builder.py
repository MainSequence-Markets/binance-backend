from __future__ import annotations

import datetime as dt
import inspect
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from src.portfolios import builder
from src.portfolios.config import (
    build_portfolio_index_unique_identifier,
    build_published_index_unique_identifier,
)


def _asset_frame() -> pd.DataFrame:
    index = pd.MultiIndex.from_tuples(
        [(dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc), "BTC/USDT__BINANCE")],
        names=["time_index", "asset_identifier"],
    )
    return pd.DataFrame({"close": [1.0]}, index=index)


def _asset_frame_at(value: str, asset_identifier: str = "BTC/USDT__BINANCE") -> pd.DataFrame:
    index = pd.MultiIndex.from_tuples(
        [(pd.Timestamp(value).to_pydatetime(), asset_identifier)],
        names=["time_index", "asset_identifier"],
    )
    return pd.DataFrame({"close": [1.0]}, index=index)


class PortfolioBuilderHelperTests(unittest.TestCase):
    def test_project_portfolio_resolver_returns_only_portfolio_identity(self) -> None:
        portfolio = SimpleNamespace(unique_identifier="portfolio-a")
        resolver = builder._ProjectPortfolioResolver(portfolio=portfolio)

        self.assertIs(
            resolver.get_or_create_from_configuration_hash(
                portfolio_configuration_hash="hash-a",
                portfolio_configuration={},
            ),
            portfolio,
        )

    def test_upsert_portfolio_identity_uses_calendar_uid_contract(self) -> None:
        fake_portfolio = SimpleNamespace(uid="portfolio-uid")

        with patch(
            "msm.api.portfolios.Portfolio.upsert",
            return_value=fake_portfolio,
        ) as upsert:
            result = builder._upsert_portfolio_identity(
                unique_identifier="portfolio-a",
                calendar_uid="calendar-uid",
                published_index_uid="index-uid",
            )

        self.assertIs(result, fake_portfolio)
        upsert.assert_called_once_with(
            unique_identifier="portfolio-a",
            calendar_uid="calendar-uid",
            published_index_uid="index-uid",
        )
        self.assertNotIn("calendar_name", upsert.call_args.kwargs)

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

    def test_run_source_bars_update_attaches_and_runs_trade_time_bars(self) -> None:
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
            result = builder._run_source_bars_update(
                asset_category_unique_identifier="BINANCE__TOP_1_MCAP",
                asset_identifiers=["BTC/USDT__BINANCE"],
                frequency_id="1d",
                namespace=None,
                emit=emitted.append,
            )

        storage_factory.assert_called_once_with("1d")
        attach_runtime.assert_called_once_with(
            [fake_storage], include_futures_scope=False
        )
        fake_node.get_asset_list.assert_called_once_with()
        self.assertEqual(
            node_factory.call_args.kwargs["config"].asset_list,
            ["BTC/USDT__BINANCE"],
        )
        fake_node.run.assert_called_once_with(debug_mode=True, force_update=True)
        self.assertIs(result, fake_node.run.return_value)
        self.assertTrue(any("source bars scope resolved" in line for line in emitted))
        self.assertTrue(any("source bars update completed" in line for line in emitted))

    def test_run_source_bars_update_attaches_futures_scope_for_futures_assets(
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
            builder._run_source_bars_update(
                asset_category_unique_identifier="BINANCE__TOP_1_MCAP",
                asset_identifiers=["BTC/USDT__BINANCE_FUTURES"],
                frequency_id="1d",
                namespace=None,
                emit=None,
            )

        attach_runtime.assert_called_once_with(
            [fake_storage], include_futures_scope=True
        )

    def test_raise_if_run_failed_detects_nested_portfolio_failure(self) -> None:
        result = {
            "portfolio_weights": None,
            "portfolio_values": (True, pd.DataFrame()),
        }

        with self.assertRaisesRegex(
            RuntimeError, "Portfolio values DataNode update failed"
        ):
            builder._raise_if_run_failed(result, "Portfolio values")

    def test_interpolated_price_asset_scope_uses_plain_tradable_identifiers(
        self,
    ) -> None:
        scope = builder._interpolated_price_asset_scope(
            ["BTC/USDT__BINANCE", "ETH/USDT__BINANCE_FUTURES"]
        )

        self.assertEqual(scope, ["BTC/USDT__BINANCE", "ETH/USDT__BINANCE_FUTURES"])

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
                    "unique_identifier": "BTC__BINANCE",
                    "spot_reference_asset_unique_identifier": "BTC__BINANCE",
                },
                {
                    "unique_identifier": "ETH/USDT__BINANCE_FUTURES",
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
            bindings = builder._resolve_portfolio_market_cap_bindings(
                ["BTC/USDT__BINANCE"]
            )

        load_lookup.assert_called_once_with(
            asset_unique_identifiers=["BTC/USDT__BINANCE"]
        )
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
        from msm.data_nodes.assets.asset_indexed import AssetIndexedDataNode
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
            AssetIndexedDataNode.asset_unique_identifiers(config.asset_list),
            ["BTC__BINANCE"],
        )

    def test_builder_uses_current_portfolio_valuation_config_contract(self) -> None:
        source = inspect.getsource(builder.build_market_cap_portfolio)

        self.assertIn("valuation_source_instance=interpolated_prices_node", source)
        self.assertIn('valuation_column="close"', source)
        self.assertNotIn("price_source_instance=interpolated_prices_node", source)
        self.assertNotIn("price_column=PriceTypeNames.CLOSE", source)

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

    def test_read_source_bars_frame_uses_api_data_node(self) -> None:
        fake_api_node = MagicMock()
        fake_api_node.get_df_between_dates.return_value = _asset_frame()

        with patch(
            "mainsequence.meta_tables.APIDataNode.build_from_table_uid",
            return_value=fake_api_node,
        ) as build_from_uid:
            frame = builder._read_source_bars_frame(
                "bars-table-uid",
                ["BTC/USDT__BINANCE"],
            )

        build_from_uid.assert_called_once_with("bars-table-uid")
        fake_api_node.get_df_between_dates.assert_called_once()
        self.assertFalse(frame.empty)

    def test_ensure_portfolio_calendar_uses_fixed_daily_window(self) -> None:
        fake_calendar = object()

        with patch(
            "src.portfolios.builder.ensure_crypto_24_7_calendar",
            return_value=fake_calendar,
        ) as ensure_calendar:
            result = builder._ensure_portfolio_calendar(emit=None)

        self.assertIs(result, fake_calendar)
        ensure_calendar.assert_called_once_with(
            valid_from=dt.date(2018, 1, 1),
            valid_to=dt.date(2028, 1, 1),
            emit=None,
        )

    def test_frame_summary_reports_rows_assets_and_range(self) -> None:
        summary = builder._frame_summary(_asset_frame())

        self.assertIn("1 rows", summary)
        self.assertIn("1 assets", summary)
        self.assertIn("2026-01-01", summary)

    def test_portfolio_graph_window_preflight_logs_existing_output_after_upstream(
        self,
    ) -> None:
        emitted: list[str] = []
        portfolio_values_node = SimpleNamespace(
            update_statistics=SimpleNamespace(
                index_progress={
                    "portfolio-a": dt.datetime(2026, 1, 3, tzinfo=dt.timezone.utc)
                },
            )
        )

        builder._assert_portfolio_graph_window_is_valid(
            portfolio_values_node=portfolio_values_node,
            portfolio_identifier="portfolio-a",
            available_source_bars=_asset_frame_at("2026-01-02T00:00:00Z"),
            available_market_cap=_asset_frame_at("2026-01-02T00:00:00Z", "BTC__BINANCE"),
            emit=emitted.append,
        )

        self.assertTrue(any("no-op update window" in line for line in emitted))

    def test_portfolio_graph_window_preflight_allows_existing_output_at_upstream_end(
        self,
    ) -> None:
        emitted: list[str] = []
        portfolio_values_node = SimpleNamespace(
            update_statistics=SimpleNamespace(
                index_progress={
                    "portfolio-a": dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc)
                },
            )
        )

        builder._assert_portfolio_graph_window_is_valid(
            portfolio_values_node=portfolio_values_node,
            portfolio_identifier="portfolio-a",
            available_source_bars=_asset_frame_at("2026-01-02T00:00:00Z"),
            available_market_cap=_asset_frame_at("2026-01-02T00:00:00Z", "BTC__BINANCE"),
            emit=emitted.append,
        )

        self.assertTrue(any("portfolio graph date preflight" in line for line in emitted))

    def test_portfolio_graph_window_preflight_ignores_global_max_for_other_portfolios(
        self,
    ) -> None:
        emitted: list[str] = []
        portfolio_values_node = SimpleNamespace(
            update_statistics=SimpleNamespace(
                index_progress={
                    "other-portfolio": dt.datetime(
                        2026, 5, 27, tzinfo=dt.timezone.utc
                    )
                },
                max_time_index_value=dt.datetime(2026, 5, 27, tzinfo=dt.timezone.utc),
            )
        )

        builder._assert_portfolio_graph_window_is_valid(
            portfolio_values_node=portfolio_values_node,
            portfolio_identifier="this-portfolio",
            available_source_bars=_asset_frame_at("2025-01-01T00:00:00Z"),
            available_market_cap=_asset_frame_at("2025-01-01T00:00:00Z", "BTC__BINANCE"),
            emit=emitted.append,
        )

        self.assertTrue(any("this-portfolio through None" in line for line in emitted))


if __name__ == "__main__":
    unittest.main()
