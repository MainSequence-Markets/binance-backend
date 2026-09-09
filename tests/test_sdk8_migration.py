from __future__ import annotations

from importlib.metadata import version
from types import SimpleNamespace

from src.data_nodes.binance_bars import (
    BinanceBarsBaseConfig,
    BinanceTradeImbalanceBarsNode,
)
from src.data_nodes.binance_bars_storage import BinanceTradeImbalanceBarsStorage
from src.migrations.registry import metatable_provider_models
from src.portfolios.market_cap_series import BinanceMarketCap, BinanceMarketCapStorage


def test_runtime_dependency_versions_are_sdk8_targets() -> None:
    assert version("mainsequence") == "8.1.8"
    assert version("ms-markets") == "1.0.13"


def test_fixed_identity_nodes_use_sdk8_output_table_hook() -> None:
    assert BinanceTradeImbalanceBarsNode._required_output_table() is BinanceTradeImbalanceBarsStorage
    assert BinanceMarketCap._required_output_table() is BinanceMarketCapStorage
    assert not hasattr(BinanceTradeImbalanceBarsNode, "_required_storage_table")
    assert not hasattr(BinanceMarketCap, "_required_storage_table")


def test_asset_scope_boundary_normalizes_legacy_asset_rows() -> None:
    config = BinanceBarsBaseConfig(
        asset_list=[
            "BTC/USDT__BINANCE",
            {"asset_identifier": "ETH/USDT__BINANCE"},
            SimpleNamespace(unique_identifier="SOL/USDT__BINANCE"),
        ]
    )

    assert config.asset_list == [
        "BTC/USDT__BINANCE",
        "ETH/USDT__BINANCE",
        "SOL/USDT__BINANCE",
    ]


def test_provider_models_have_sdk8_catalog_metadata() -> None:
    models = metatable_provider_models()

    assert {model.__markets_base_identifier__ for model in models} == {
        "binance_1d_trade_bars",
        "BinanceAssetCharacteristics",
        "BinanceSpotAccountDetails",
        "BinanceFuturesAccountDetail",
        "BinanceMarketCapTS",
    }
    for model in models:
        assert model.__metatable_description__.strip()
        for column in model.__table__.columns:
            assert column.info.get("label"), f"{model.__name__}.{column.name} has no label"
            assert column.info.get(
                "description"
            ), f"{model.__name__}.{column.name} has no description"
