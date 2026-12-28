"""Asset registration helpers for Binance connectors."""

from .binance_asset_details import (
    BINANCE_IDENTIFIER_PREFIX,
    BinanceAssetDetails,
    BinanceAssetDetailsTable,
    asset_type_from_binance_class,
    binance_details_for_asset_id,
    binance_details_for_asset_uid,
    build_binance_unique_identifier,
    parse_binance_unique_identifier,
)
from .binance_instruments import (
    AssetRegistrationProgressCallback,
    BinanceAssetRecord,
    BinanceInstrumentRegistrationPlan,
    BinanceInstrumentRegistrationResolution,
    RegisteredBinanceAssetReference,
    build_binance_instrument_registration_plan,
    build_binance_instrument_trading_client,
    register_binance_instrument_assets,
    resolve_binance_instrument_registration_plan,
)
from .catalog import get_asset, list_assets

__all__ = [
    "BINANCE_IDENTIFIER_PREFIX",
    "BinanceAssetDetails",
    "BinanceAssetDetailsTable",
    "BinanceAssetRecord",
    "BinanceInstrumentRegistrationPlan",
    "AssetRegistrationProgressCallback",
    "BinanceInstrumentRegistrationResolution",
    "RegisteredBinanceAssetReference",
    "binance_details_for_asset_id",
    "binance_details_for_asset_uid",
    "asset_type_from_binance_class",
    "build_binance_unique_identifier",
    "build_binance_instrument_registration_plan",
    "build_binance_instrument_trading_client",
    "get_asset",
    "list_assets",
    "parse_binance_unique_identifier",
    "register_binance_instrument_assets",
    "resolve_binance_instrument_registration_plan",
]
