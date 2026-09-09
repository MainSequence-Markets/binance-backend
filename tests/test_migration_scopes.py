from __future__ import annotations

import unittest


class MigrationScopeResolutionTests(unittest.TestCase):
    def test_provider_uses_project_namespace(self) -> None:
        from src.migrations import (
            PROJECT_METATABLE_NAMESPACE,
            BinanceConnectorsAlembicVersion,
            migration,
        )
        from src.settings import PROJECT_NAMESPACE

        self.assertEqual(PROJECT_METATABLE_NAMESPACE, PROJECT_NAMESPACE)
        self.assertEqual(migration.migration_namespace, PROJECT_NAMESPACE)
        self.assertEqual(
            BinanceConnectorsAlembicVersion.__metatable_namespace__,
            PROJECT_NAMESPACE,
        )
        self.assertTrue(str(migration.version_path).endswith("versions/binance_connectors"))

    def test_resolve_scope_accepts_authored_base_identifier(self) -> None:
        from src.migrations.scopes import resolve_scope
        from src.portfolios.market_cap_series import BinanceMarketCapStorage

        self.assertEqual(resolve_scope(["BinanceMarketCapTS"]), [BinanceMarketCapStorage])

    def test_resolve_scope_accepts_resolved_metatable_identifier(self) -> None:
        from src.migrations.scopes import resolve_scope
        from src.portfolios.market_cap_series import BinanceMarketCapStorage

        self.assertEqual(
            resolve_scope([BinanceMarketCapStorage.__metatable_identifier__]),
            [BinanceMarketCapStorage],
        )

    def test_resolve_scope_accepts_dynamic_bar_base_identifier(self) -> None:
        from src.data_nodes.binance_bars_storage import trade_time_bars_storage
        from src.migrations.scopes import resolve_scope

        expected = trade_time_bars_storage("1d")
        self.assertEqual(resolve_scope(["binance_1d_trade_bars"]), [expected])

    def test_bars_frequency_scope_is_trade_time_only(self) -> None:
        from src.data_nodes.binance_bars_storage import (
            kline_bars_storage,
            trade_time_bars_storage,
        )
        from src.migrations.scopes import resolve_scope

        self.assertEqual(resolve_scope(["bars:1d"]), [trade_time_bars_storage("1d")])
        self.assertEqual(
            resolve_scope(["bars:kline:1d"]),
            [kline_bars_storage("1d")],
        )

    def test_default_provider_scope_does_not_include_all_bar_combinations(self) -> None:
        from src.account.binance_account_details import (
            BinanceFuturesAccountDetail,
            BinanceSpotAccountDetails,
        )
        from src.data_nodes.binance_bars_storage import trade_time_bars_storage
        from src.migrations.registry import metatable_provider_models

        models = metatable_provider_models()

        self.assertIn(BinanceSpotAccountDetails, models)
        self.assertIn(BinanceFuturesAccountDetail, models)
        self.assertIn(trade_time_bars_storage("1d"), models)
        self.assertNotIn(trade_time_bars_storage("1h"), models)


if __name__ == "__main__":
    unittest.main()
