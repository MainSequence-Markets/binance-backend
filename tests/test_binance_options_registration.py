from __future__ import annotations

import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.assets.binance_options import (
    BinanceOptionAssetDefinition,
    BinanceOptionsAssetKind,
    BinanceOptionsCurrencyAssetDefinition,
    BinanceOptionsPricingConfiguration,
    BinanceOptionsRegistrationPlan,
    register_binance_options_assets,
)


class _FakeAssetType:
    """Records each payload of the set-based ``AssetType.upsert_many`` row call."""

    calls: list[dict] = []

    @classmethod
    def upsert_many(cls, payloads):
        cls.calls.extend(payloads)
        return [SimpleNamespace(**payload) for payload in payloads]


class _FakeAsset:
    """Records each payload of the set-based ``Asset.upsert_many`` row call."""

    calls: list[dict] = []

    @classmethod
    def upsert_many(cls, payloads):
        cls.calls.extend(payloads)
        return [
            SimpleNamespace(uid=f"uid-{payload['unique_identifier']}", **payload)
            for payload in payloads
        ]


def _currency(symbol: str) -> BinanceOptionsCurrencyAssetDefinition:
    unique_identifier = f"{symbol}__BINANCE_OPTIONS"
    return BinanceOptionsCurrencyAssetDefinition(
        asset_symbol=symbol,
        unique_identifier=unique_identifier,
        is_option_asset=True,
        pricing_configuration=BinanceOptionsPricingConfiguration(
            asset_kind=BinanceOptionsAssetKind.CURRENCY,
            unique_identifier=unique_identifier,
            base_asset=unique_identifier,
            base_asset_symbol=symbol,
        ),
    )


def _option() -> BinanceOptionAssetDefinition:
    unique_identifier = "BTC/USDT_260327_100000_C__BINANCE_OPTIONS"
    return BinanceOptionAssetDefinition(
        symbol="BTC-260327-100000-C",
        status="TRADING",
        unique_identifier=unique_identifier,
        option_side="CALL",
        strike_price="100000",
        expiry_date=dt.datetime(2026, 3, 27, tzinfo=dt.timezone.utc),
        underlying_symbol="BTCUSDT",
        base_asset_symbol="BTC",
        quote_asset_symbol="USDT",
        settle_asset_symbol="USDT",
        base_asset_unique_identifier="BTC__BINANCE_OPTIONS",
        quote_asset_unique_identifier="USDT__BINANCE_OPTIONS",
        settle_asset_unique_identifier="USDT__BINANCE_OPTIONS",
        naked_sell_allowed=False,
        contract_unit=1.0,
        price_scale=2,
        quantity_scale=3,
        min_qty="0.01",
        max_qty="100",
        initial_margin="0.15",
        maintenance_margin="0.075",
        min_initial_margin="0.15",
        min_maintenance_margin="0.075",
        liquidation_fee_rate="0.01",
        underlying_spot_reference_unique_identifier="BTC/USDT__BINANCE",
        pricing_configuration=BinanceOptionsPricingConfiguration(
            asset_kind=BinanceOptionsAssetKind.OPTION,
            unique_identifier=unique_identifier,
            base_asset="BTC__BINANCE_OPTIONS",
            quote_asset="USDT__BINANCE_OPTIONS",
            settle_asset="USDT__BINANCE_OPTIONS",
            base_asset_symbol="BTC",
            quote_asset_symbol="USDT",
            settle_asset_symbol="USDT",
            binance_symbol="BTC-260327-100000-C",
        ),
    )


class BinanceOptionsRegistrationTests(unittest.TestCase):
    def setUp(self) -> None:
        _FakeAsset.calls = []
        _FakeAssetType.calls = []

    def test_options_registration_uses_msm_asset_table_and_snapshots(self) -> None:
        plan = BinanceOptionsRegistrationPlan(
            generated_at=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
            currencies=[_currency("BTC"), _currency("USDT")],
            options=[_option()],
        )

        with (
            patch("src.assets.binance_options.create_spot_markets_runtime"),
            patch(
                "src.assets.msm_asset_registry._load_msm_assets_api",
                return_value=(_FakeAsset, _FakeAssetType),
            ),
            patch(
                "src.assets.msm_asset_registry.query_msm_assets_by_unique_identifier",
                return_value={},
            ),
            patch(
                "src.assets.msm_asset_registry.publish_msm_asset_registration_snapshots"
            ) as publish_snapshots,
        ):
            result = register_binance_options_assets(plan=plan)

        self.assertEqual(
            [call["asset_type"] for call in _FakeAssetType.calls],
            ["currency", "option"],
        )
        self.assertEqual(
            [call["unique_identifier"] for call in _FakeAsset.calls],
            [
                "BTC__BINANCE_OPTIONS",
                "USDT__BINANCE_OPTIONS",
                "BTC/USDT_260327_100000_C__BINANCE_OPTIONS",
            ],
        )
        self.assertEqual(
            sorted(result["created_currencies"]),
            ["BTC__BINANCE_OPTIONS", "USDT__BINANCE_OPTIONS"],
        )
        self.assertEqual(
            sorted(result["created_options"]),
            ["BTC/USDT_260327_100000_C__BINANCE_OPTIONS"],
        )
        publish_snapshots.assert_called_once()
        snapshot_rows = [
            {
                "asset_identifier": definition.unique_identifier,
                **definition.snapshot,
            }
            for definition in publish_snapshots.call_args.args[0]
        ]
        self.assertEqual(
            [row["asset_identifier"] for row in snapshot_rows],
            [
                "BTC__BINANCE_OPTIONS",
                "USDT__BINANCE_OPTIONS",
                "BTC/USDT_260327_100000_C__BINANCE_OPTIONS",
            ],
        )


if __name__ == "__main__":
    unittest.main()
