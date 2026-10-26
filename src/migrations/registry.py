"""Project-owned MetaTable models managed by the project's Alembic migration provider.

Mirrors the ms-markets ``migrations/registry.py`` pattern: collect the project's MetaTable models and
let the ``metatables.migrations.build_metatable_model_registry`` helper keep only the managed
MetaTable contracts and dedupe them. The resulting tuple is what ``src.migrations:migration``
registers.
"""

from __future__ import annotations

from msm.base import MarketsBase

from metatables.migrations import build_metatable_model_registry


def _metatable_provider_model_sources() -> list[type[MarketsBase]]:
    """The project-owned MetaTable models the project Alembic provider manages."""

    from src.account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )
    from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
    from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from src.data_nodes.binance_bars_storage import trade_time_bars_storage
    from src.funding.storage import BinancePerpetualFundingRateStorage
    from src.market_data import project_market_data_configuration_models
    from src.portfolios.configurations import project_portfolio_configuration_models
    from src.portfolios.marks import BinancePortfolioMarkStorage
    from src.portfolios.series_instances import provider_series_models
    from src.universes.derived_registry import (
        DerivedUniverseMappingTable,
        DerivedUniverseTable,
    )
    from src.universes.registry import AssetUniverseTable
    from src.universes.sources import UniverseSourceTable

    return [
        trade_time_bars_storage("1d"),
        BinanceAssetCharacteristicsTable,
        BinanceSpotAccountDetails,
        BinanceFuturesAccountDetail,
        UniverseSourceTable,
        AssetUniverseTable,
        DerivedUniverseTable,
        DerivedUniverseMappingTable,
        BaseCurrencyMarketCapStorage,
        BinancePerpetualFundingRateStorage,
        BinancePortfolioMarkStorage,
        *project_market_data_configuration_models(),
        *project_portfolio_configuration_models(),
        # The ms-markets portfolio contract instances this connector owns (ms-markets ADR 0047).
        *provider_series_models(),
    ]


METATABLE_PROVIDER_MODELS: tuple[type[MarketsBase], ...] = tuple(
    build_metatable_model_registry(
        _metatable_provider_model_sources(),
        base=MarketsBase,
    )
)
"""Project-owned MetaTable models managed by the project Alembic provider."""


def metatable_provider_models() -> list[type[MarketsBase]]:
    """Return the project-owned MetaTable provider model scope."""

    return list(METATABLE_PROVIDER_MODELS)


__all__ = [
    "METATABLE_PROVIDER_MODELS",
    "metatable_provider_models",
]
