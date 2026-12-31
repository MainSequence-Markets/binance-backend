"""Every project table lives in the `binance-connectors` namespace (ms-markets ADR 0047).

ADR 0025 starts in the existing namespace with fresh catalog and physical table identities.
"""

from __future__ import annotations

from binance_connectors.migrations import all_project_metatable_models

PHYSICAL_TABLES = {
    "BinanceAssetDetailsTable": ("binance_v2__asset_binance", "BinanceAssetDetails"),
    "BinanceInstrumentBars1dSpotRawStorage": (
        "binance_v2__bars_1d_spot_raw",
        "binance_instrument_bars_1d_spot_raw",
    ),
    "BinanceInstrumentBars1dUsdmRawStorage": (
        "binance_v2__bars_1d_usdm_raw",
        "binance_instrument_bars_1d_usdm_raw",
    ),
    "SpotAccountDetails": ("binance_v2__acct_spot", "BinanceSpotAccountDetailsV2"),
    "UsdmAccountDetails": ("binance_v2__acct_usdm", "BinanceUsdmAccountDetails"),
    "AccountKeyRequestTable": ("binance_v2__account_key_request", "AccountKeyRequest"),
    "BinanceBarsConfigurationTable": (
        "binance_v2__bars_configuration",
        "BinanceBarsConfigurationV2",
    ),
    "BinanceBarsConfigurationAssetTable": (
        "binance_v2__bars_configuration_asset",
        "BinanceBarsConfigurationAsset",
    ),
    "AssetRegistrationOperationTable": (
        "binance_v2__asset_registration_operation",
        "AssetRegistrationOperation",
    ),
    "AccountSyncOperationTable": (
        "binance_v2__account_sync_operation",
        "AccountSyncOperation",
    ),
    "PortfolioRebalanceConfigurationTable": (
        "binance_v2__portfolio_rebalance_configuration",
        "PortfolioRebalanceConfigurationV2",
    ),
    "BinancePortfolioConfigurationTable": (
        "binance_v2__portfolio_configuration",
        "BinancePortfolioConfiguration",
    ),
    "SignalDefinitionTable": ("binance_v2__signal_definition", "BinanceSignalDefinition"),
    "SignalAssetTable": ("binance_v2__signal_asset", "SignalAsset"),
    "EndedPortfolioTable": ("binance_v2__ended_portfolio", "BinanceEndedPortfolio"),
    "BinancePortfolioMarkStorage": ("binance_v2__usdm_mark_1d", "BinanceUsdmMarkTS"),
    "BinancePerpetualFundingRateStorage": (
        "binance_v2__perpetual_funding_rate",
        "BinancePerpetualFundingRateTSV2",
    ),
}


def test_every_project_table_is_registered_in_the_project_namespace() -> None:
    models = {model.__name__: model for model in all_project_metatable_models()}

    assert set(PHYSICAL_TABLES) <= set(models)
    for name, model in models.items():
        assert model.__table__.info["namespace"] == "binance-connectors", name
        assert model.__metatable_identifier__.startswith("binance-connectors."), name


def test_the_fresh_installation_uses_independent_physical_and_catalog_identities() -> None:
    models = {model.__name__: model for model in all_project_metatable_models()}

    for name, (physical_name, authored) in PHYSICAL_TABLES.items():
        model = models[name]
        assert model.__table__.name == physical_name
        assert model.__metatable_identifier__ == f"binance-connectors.{authored}"


def test_project_row_classes_stay_on_the_local_runtime() -> None:
    """Under the remote backend a Markets-owned row class runs on the Markets API."""
    from msm.api.remote import is_markets_owned

    from binance_connectors.account.key_requests import AccountKeyRequest
    from binance_connectors.assets.binance_asset_details import BinanceAssetDetails
    from binance_connectors.market_data.configurations import BinanceBarsConfiguration
    from binance_connectors.operations.account_sync import AccountSyncOperation
    from binance_connectors.operations.asset_registration import AssetRegistrationOperation
    from binance_connectors.portfolios.configurations import (
        BinancePortfolioConfiguration,
        PortfolioRebalanceConfiguration,
    )

    for row in (
        AccountKeyRequest,
        AccountSyncOperation,
        BinanceAssetDetails,
        BinanceBarsConfiguration,
        AssetRegistrationOperation,
        BinancePortfolioConfiguration,
        PortfolioRebalanceConfiguration,
    ):
        assert not is_markets_owned(row), row.__name__
