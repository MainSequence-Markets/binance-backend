from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd

from src.portfolios import builder


def _asset_frame() -> pd.DataFrame:
    index = pd.MultiIndex.from_tuples(
        [(dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc), "BTC/USDT__BINANCE")],
        names=["time_index", "asset_identifier"],
    )
    return pd.DataFrame({"close": [1.0]}, index=index)


class PortfolioBuilderHelperTests(unittest.TestCase):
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
            ),
        ):
            result = builder._run_source_bars_update(
                asset_category_unique_identifier="BINANCE__TOP_1_MCAP_SPOT__USDT",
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
                asset_category_unique_identifier="BINANCE__TOP_1_MCAP_FUTURES__USDT",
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

    def test_market_cap_signal_scope_preserves_tradable_and_base_currency_reference(
        self,
    ) -> None:
        bindings = [
            builder.PortfolioMarketCapAssetBinding(
                asset_identifier="BTC/USDT__BINANCE",
                unique_identifier="BTC/USDT__BINANCE",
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
                    "asset_identifier": "BTC/USDT__BINANCE",
                    "unique_identifier": "BTC/USDT__BINANCE",
                    "base_asset_unique_identifier": "BTC__BINANCE",
                    "quote_asset_unique_identifier": "USDT__BINANCE",
                    "spot_reference_asset_unique_identifier": "BTC__BINANCE",
                },
                {
                    "asset_identifier": "ETH/USDT__BINANCE_FUTURES",
                    "unique_identifier": "ETH/USDT__BINANCE_FUTURES",
                    "base_asset_unique_identifier": "ETH__BINANCE",
                    "quote_asset_unique_identifier": "USDT__BINANCE",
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
        self.assertEqual(bindings[0].unique_identifier, "BTC/USDT__BINANCE")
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
                    unique_identifier="BTC/USDT__BINANCE",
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
            ["BTC/USDT__BINANCE"],
        )

    def test_market_cap_time_series_identifier_uses_registered_storage_identifier(
        self,
    ) -> None:
        with patch.object(
            builder.BinanceMarketCapStorage,
            "metatable_identifier",
            return_value="mainsequence.examples.BinanceMarketCapTS",
        ):
            self.assertEqual(
                builder._market_cap_time_series_identifier(),
                "mainsequence.examples.BinanceMarketCapTS",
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
            result = builder._ensure_portfolio_calendar()

        self.assertIs(result, fake_calendar)
        ensure_calendar.assert_called_once_with(
            valid_from=dt.date(2018, 1, 1),
            valid_to=dt.date(2028, 1, 1),
        )

    def test_frame_summary_reports_rows_assets_and_range(self) -> None:
        summary = builder._frame_summary(_asset_frame())

        self.assertIn("1 rows", summary)
        self.assertIn("1 assets", summary)
        self.assertIn("2026-01-01", summary)


if __name__ == "__main__":
    unittest.main()
