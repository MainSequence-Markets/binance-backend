"""Public Market Data capability for Binance OHLCV storage and updates."""

from __future__ import annotations

from importlib import import_module

_LAZY_IMPORTS = {
    "ASSET_SOURCES": ("binance_connectors.market_data.configurations", "ASSET_SOURCES"),
    "BinanceBarsConfiguration": (
        "binance_connectors.market_data.configurations",
        "BinanceBarsConfiguration",
    ),
    "BinanceBarsConfigurationAssetTable": (
        "binance_connectors.market_data.configurations",
        "BinanceBarsConfigurationAssetTable",
    ),
    "BinanceBarsConfigurationTable": (
        "binance_connectors.market_data.configurations",
        "BinanceBarsConfigurationTable",
    ),
    "BINANCE_INSTRUMENT_BARS_STORAGE_BY_TRIPLE": (
        "binance_connectors.market_data.storage",
        "BINANCE_INSTRUMENT_BARS_STORAGE_BY_TRIPLE",
    ),
    "BinanceInstrumentBars1dSpotRawStorage": (
        "binance_connectors.market_data.storage",
        "BinanceInstrumentBars1dSpotRawStorage",
    ),
    "BinanceInstrumentBarsConfig": (
        "binance_connectors.market_data.binance_bars",
        "BinanceInstrumentBarsConfig",
    ),
    "BinanceInstrumentBarsNode": (
        "binance_connectors.market_data.binance_bars",
        "BinanceInstrumentBarsNode",
    ),
    "normalize_frequency_id": (
        "binance_connectors.market_data.binance_bars_support",
        "normalize_frequency_id",
    ),
    "project_storage_models": (
        "binance_connectors.market_data.storage",
        "project_storage_models",
    ),
    "storage_for": ("binance_connectors.market_data.storage", "storage_for"),
    "MarketDataDataset": ("binance_connectors.market_data.services", "MarketDataDataset"),
    "build_market_data_update": (
        "binance_connectors.market_data.services",
        "build_market_data_update",
    ),
    "execute_market_data_update": (
        "binance_connectors.market_data.services",
        "execute_market_data_update",
    ),
    "get_market_data_dataset": (
        "binance_connectors.market_data.services",
        "get_market_data_dataset",
    ),
    "list_market_data_datasets": (
        "binance_connectors.market_data.services",
        "list_market_data_datasets",
    ),
    "create_bar_configuration": (
        "binance_connectors.market_data.configurations",
        "create_bar_configuration",
    ),
    "delete_bar_configuration": (
        "binance_connectors.market_data.configurations",
        "delete_bar_configuration",
    ),
    "get_bar_configuration": (
        "binance_connectors.market_data.configurations",
        "get_bar_configuration",
    ),
    "bar_configuration_account_uid": (
        "binance_connectors.market_data.configurations",
        "bar_configuration_account_uid",
    ),
    "create_portfolio_bar_configuration": (
        "binance_connectors.market_data.configurations",
        "create_portfolio_bar_configuration",
    ),
    "portfolio_bar_configuration": (
        "binance_connectors.market_data.configurations",
        "portfolio_bar_configuration",
    ),
    "portfolio_bar_configurations": (
        "binance_connectors.market_data.configurations",
        "portfolio_bar_configurations",
    ),
    "list_bar_configurations": (
        "binance_connectors.market_data.configurations",
        "list_bar_configurations",
    ),
    "project_configuration_models": (
        "binance_connectors.market_data.configurations",
        "project_configuration_models",
    ),
    "query_price_observations": (
        "binance_connectors.market_data.services",
        "query_price_observations",
    ),
    "resolve_market_data_update": (
        "binance_connectors.market_data.services",
        "resolve_market_data_update",
    ),
    "scheduled_bar_configuration_uids": (
        "binance_connectors.market_data.configurations",
        "scheduled_bar_configuration_uids",
    ),
    "update_bar_configuration": (
        "binance_connectors.market_data.configurations",
        "update_bar_configuration",
    ),
    "validate_configuration_scope": (
        "binance_connectors.market_data.configurations",
        "validate_configuration_scope",
    ),
}

__all__ = list(_LAZY_IMPORTS)


def __getattr__(name: str):
    if name in _LAZY_IMPORTS:
        module_name, attr_name = _LAZY_IMPORTS[name]
        value = getattr(import_module(module_name), attr_name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)
