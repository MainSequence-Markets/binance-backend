"""Scoped migration providers — generate a revision for a chosen subset of project tables.

`metatables migrations revision --provider src.migrations:migration` autogenerates **all** project
tables. This module builds providers scoped to a named subset so a revision creates only the tables we
want (avoiding DB clutter). Scoped providers reuse the **same** version table + locations as the full
``migration`` (``SHARED_PROVIDER_KWARGS``) — only ``metatable_models`` differs — so scoped revisions
chain in one ordered history. The ``migrations revision`` wrapper CLI drives this.

Scope tokens: named groups (``assets``, ``accounts``, ``portfolio``, ``universes``,
``market-cap``, ``bars``, ``bars:imbalance``, ``portfolio-series``, ``all``), trade-time bars
(``bars:1d`` / ``bars:trade:1d``), kline bars
(``bars:kline:1d``), or an explicit ``__markets_base_identifier__`` / resolved
``__metatable_identifier__``.
"""

from __future__ import annotations

from typing import Any

from metatables.migrations import build_metatable_migration_provider

from .registry import metatable_provider_models


def _scope_groups() -> dict[str, list[type]]:
    """Named scope groups → the project models they include (deferred imports; offline-safe)."""

    from src.account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )
    from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
    from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from src.data_nodes.binance_bars_storage import (
        SUPPORTED_BAR_FREQUENCIES,
        BinanceTradeImbalanceBarsStorage,
        kline_bars_storage,
        trade_time_bars_storage,
    )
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

    groups: dict[str, list[type]] = {
        "assets": [BinanceAssetCharacteristicsTable],
        "accounts": [BinanceSpotAccountDetails, BinanceFuturesAccountDetail],
        "accounts:spot": [BinanceSpotAccountDetails],
        "accounts:futures": [BinanceFuturesAccountDetail],
        "portfolio": [BaseCurrencyMarketCapStorage],
        "universes": [
            UniverseSourceTable,
            AssetUniverseTable,
            DerivedUniverseTable,
            DerivedUniverseMappingTable,
        ],
        "market-cap": [BaseCurrencyMarketCapStorage],
        "funding": [BinancePerpetualFundingRateStorage],
        "portfolio-accounting": [
            BinanceAssetCharacteristicsTable,
            BinancePerpetualFundingRateStorage,
            BinancePortfolioMarkStorage,
        ],
        "portfolio-configurations": [
            UniverseSourceTable,
            AssetUniverseTable,
            DerivedUniverseTable,
            DerivedUniverseMappingTable,
            *project_market_data_configuration_models(),
            *project_portfolio_configuration_models(),
        ],
        "bars": [
            trade_time_bars_storage("1d"),
            *project_market_data_configuration_models(),
        ],
        "bars:trade": [
            trade_time_bars_storage("1d"),
            *project_market_data_configuration_models(),
        ],
        "bars:kline": [kline_bars_storage("1d")],
        "bars:imbalance": [BinanceTradeImbalanceBarsStorage],
        "portfolio-series": list(provider_series_models()),
        "all": list(metatable_provider_models()),
    }
    for freq in SUPPORTED_BAR_FREQUENCIES:
        groups[f"bars:{freq}"] = [trade_time_bars_storage(freq)]
        groups[f"bars:trade:{freq}"] = [trade_time_bars_storage(freq)]
        groups[f"bars:kline:{freq}"] = [kline_bars_storage(freq)]
    return groups


def _explicit_table_models() -> list[type]:
    """All project table classes accepted by explicit identifier lookup."""

    from src.account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )
    from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
    from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from src.data_nodes.binance_bars_storage import (
        SUPPORTED_BAR_FREQUENCIES,
        BinanceTradeImbalanceBarsStorage,
        kline_bars_storage,
        trade_time_bars_storage,
    )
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
        BinanceAssetCharacteristicsTable,
        BinanceSpotAccountDetails,
        BinanceFuturesAccountDetail,
        BinanceTradeImbalanceBarsStorage,
        UniverseSourceTable,
        AssetUniverseTable,
        DerivedUniverseTable,
        DerivedUniverseMappingTable,
        BaseCurrencyMarketCapStorage,
        BinancePerpetualFundingRateStorage,
        BinancePortfolioMarkStorage,
        *project_market_data_configuration_models(),
        *project_portfolio_configuration_models(),
        *[trade_time_bars_storage(freq) for freq in SUPPORTED_BAR_FREQUENCIES],
        *[kline_bars_storage(freq) for freq in SUPPORTED_BAR_FREQUENCIES],
        *provider_series_models(),
    ]


def scope_names() -> list[str]:
    """Sorted list of known scope group names (for help text / errors)."""

    return sorted(_scope_groups())


def resolve_scope(selection: list[str]) -> list[type]:
    """Resolve scope tokens (group names / ``bars:<freq>`` / explicit identifiers) to a model subset."""

    from msm.settings import markets_configured_namespace

    from src.settings import PROJECT_NAMESPACE

    groups = _scope_groups()
    # Key explicit identifiers by the authored base and the resolved namespaced identifier.
    namespace_prefix = f"{markets_configured_namespace(PROJECT_NAMESPACE)}."
    by_identifier: dict[str, type] = {}
    for model in _explicit_table_models():
        authored_identifier = str(
            getattr(model, "__markets_base_identifier__", "")
            or getattr(model, "__markets_authored_identifier__", "")
        )
        if authored_identifier:
            by_identifier[authored_identifier] = model
        identifier = str(model.__metatable_identifier__)
        by_identifier[identifier] = model
        if identifier.startswith(namespace_prefix):
            by_identifier[identifier[len(namespace_prefix) :]] = model

    resolved: list[type] = []
    seen: set[type] = set()
    unknown: list[str] = []
    for raw in selection:
        token = raw.strip()
        if not token:
            continue
        models = groups.get(token)
        if models is None and token in by_identifier:
            models = [by_identifier[token]]
        if models is None:
            unknown.append(token)
            continue
        for model in models:
            if model not in seen:
                seen.add(model)
                resolved.append(model)

    if unknown:
        raise ValueError(
            f"Unknown migration scope(s): {', '.join(unknown)}. "
            f"Known groups: {', '.join(scope_names())}; or an explicit table identifier."
        )
    if not resolved:
        raise ValueError("Migration scope resolved to no tables.")
    return resolved


def build_scoped_provider(models: list[type]) -> Any:
    """Provider scoped to ``models``, sharing the full provider's version table + locations."""

    from . import (
        SHARED_PROVIDER_KWARGS,
        project_include_object_hook,
        project_target_metadata_for_models,
    )

    provider_kwargs = dict(SHARED_PROVIDER_KWARGS)
    provider_kwargs["target_metadata"] = project_target_metadata_for_models(models)
    return build_metatable_migration_provider(
        **provider_kwargs,
        metatable_models=list(models),
        include_object_hook=project_include_object_hook,
    )


# Set in-process by the wrapper CLI before invoking the ``metatables`` revision command: the
# client resolves a provider reference to an AlembicMetaTableMigration **object** (not a
# factory), so we stash the scoped object here and point
# ``--provider src.migrations.scopes:active_scoped_provider`` at it.
active_scoped_provider: Any = None


__all__ = [
    "active_scoped_provider",
    "build_scoped_provider",
    "resolve_scope",
    "scope_names",
]
