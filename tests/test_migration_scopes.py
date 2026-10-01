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
        from src.universes.derived_registry import (
            DerivedUniverseMappingTable,
            DerivedUniverseTable,
        )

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

    def test_adr_0012_scopes_resolve_in_dependency_order(self) -> None:
        from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
        from src.migrations.scopes import resolve_scope
        from src.universes.derived_registry import (
            DerivedUniverseMappingTable,
            DerivedUniverseTable,
        )
        from src.universes.registry import AssetUniverseTable
        from src.universes.sources import UniverseSourceTable

        self.assertEqual(
            resolve_scope(["universes"]),
            [
                UniverseSourceTable,
                AssetUniverseTable,
                DerivedUniverseTable,
                DerivedUniverseMappingTable,
            ],
        )
        self.assertEqual(resolve_scope(["market-cap"]), [BaseCurrencyMarketCapStorage])

    def test_legacy_and_universe_market_cap_names_share_one_table_model(self) -> None:
        from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
        from src.portfolios.market_cap_series import BinanceMarketCapStorage

        self.assertIs(BaseCurrencyMarketCapStorage, BinanceMarketCapStorage)

    def test_default_provider_contains_adr_0012_models(self) -> None:
        from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
        from src.migrations.registry import metatable_provider_models
        from src.universes.registry import AssetUniverseTable
        from src.universes.sources import UniverseSourceTable

        models = metatable_provider_models()
        self.assertLess(models.index(UniverseSourceTable), models.index(AssetUniverseTable))
        self.assertIn(BaseCurrencyMarketCapStorage, models)

    def test_adr_0013_scope_contains_local_fk_dependencies_and_configurations(self) -> None:
        from src.market_data import project_market_data_configuration_models
        from src.migrations.scopes import resolve_scope
        from src.portfolios.configurations import project_portfolio_configuration_models
        from src.universes.derived_registry import (
            DerivedUniverseMappingTable,
            DerivedUniverseTable,
        )
        from src.universes.registry import AssetUniverseTable
        from src.universes.sources import UniverseSourceTable

        self.assertEqual(
            resolve_scope(["portfolio-configurations"]),
            [
                UniverseSourceTable,
                AssetUniverseTable,
                DerivedUniverseTable,
                DerivedUniverseMappingTable,
                *project_market_data_configuration_models(),
                *project_portfolio_configuration_models(),
            ],
        )

    def test_adr_0014_portfolio_accounting_scope_contains_owned_dependencies(self) -> None:
        from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
        from src.funding.storage import BinancePerpetualFundingRateStorage
        from src.migrations.scopes import resolve_scope
        from src.portfolios.marks import BinancePortfolioMarkStorage

        self.assertEqual(
            resolve_scope(["portfolio-accounting"]),
            [
                BinanceAssetCharacteristicsTable,
                BinancePerpetualFundingRateStorage,
                BinancePortfolioMarkStorage,
            ],
        )


if __name__ == "__main__":
    unittest.main()
