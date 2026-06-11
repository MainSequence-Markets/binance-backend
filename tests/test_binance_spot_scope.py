from __future__ import annotations

import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from msm.data_nodes import (
    AssetIndexedDataNode,
    AssetIndexedDataNodeConfiguration,
)

from src.assets.binance_asset_characteristics import (
    BinanceSpotAssetCharacteristicsLookup,
)
from src.assets.binance_spot_scope import (
    binance_symbol_from_spot_unique_identifier,
    normalize_spot_ticker_unique_identifier,
    resolve_spot_assets_from_category_unique_identifier,
)
from src.assets import binance_spot_scope
from src.data_nodes.binance_bars_support import BinanceAssetBinding
from src.binance_raw_locations import SPOT_SOURCE_KIND
from src.data_nodes.binance_bars import BaseBinanceBarsNode, BinanceBarsBaseConfig
from src.settings import BINANCE_MARKET_TYPE, BINANCE_VENUE


class BinanceSpotScopeTests(unittest.TestCase):
    def test_normalize_spot_ticker_unique_identifier_uses_stable_binance_uid(self) -> None:
        self.assertEqual(
            normalize_spot_ticker_unique_identifier("btc/usdt"),
            "BTC/USDT__BINANCE",
        )
        self.assertEqual(
            normalize_spot_ticker_unique_identifier("BTC/USDT__BINANCE"),
            "BTC/USDT__BINANCE",
        )
        self.assertEqual(
            binance_symbol_from_spot_unique_identifier("BTC/USDT__BINANCE"),
            "BTCUSDT",
        )

    def test_normalize_spot_ticker_rejects_ambiguous_symbols(self) -> None:
        with self.assertRaisesRegex(ValueError, "Spot ticker scope"):
            normalize_spot_ticker_unique_identifier("BTCUSDT")

    def test_query_spot_assets_by_unique_identifier_uses_bulk_markets_lookup(self) -> None:
        asset_uid = uuid.uuid4()
        search_calls: list[dict[str, object]] = []

        class FakeAsset:
            __table__ = object()

            @staticmethod
            def _active_context() -> str:
                return "CTX"

            @staticmethod
            def model_validate(row: dict[str, object]) -> SimpleNamespace:
                return SimpleNamespace(**row)

        def fake_search_model(
            context: str,
            *,
            model: object,
            filters: dict[str, object],
            in_filters: dict[str, list[str]],
            limit: int,
        ) -> dict[str, object]:
            search_calls.append(
                {
                    "context": context,
                    "model": model,
                    "filters": filters,
                    "in_filters": in_filters,
                    "limit": limit,
                }
            )
            return {
                "rows": [
                    {
                        "uid": asset_uid,
                        "unique_identifier": "BTC/USDT__BINANCE",
                        "asset_type": "currency_spot",
                    }
                ]
            }

        with (
            patch("src.assets.binance_spot_scope.create_spot_markets_runtime"),
            patch(
                "src.assets.binance_spot_scope._load_msm_assets_api",
                return_value=(FakeAsset, object(), object()),
            ),
            patch(
                "src.assets.binance_spot_scope._load_msm_query_helpers",
                return_value=(lambda result: result["rows"], fake_search_model),
            ),
        ):
            assets = binance_spot_scope._query_spot_assets_by_unique_identifier(
                ["BTC/USDT__BINANCE"]
            )

        self.assertEqual(set(assets.keys()), {"BTC/USDT__BINANCE"})
        self.assertEqual(
            search_calls,
            [
                {
                    "context": "CTX",
                    "model": FakeAsset.__table__,
                    "filters": {"asset_type": "currency_spot"},
                    "in_filters": {"unique_identifier": ["BTC/USDT__BINANCE"]},
                    "limit": 500,
                }
            ],
        )

    def test_resolve_spot_assets_from_category_uses_uuid_memberships(self) -> None:
        category_uid = uuid.uuid4()
        asset_uid = uuid.uuid4()
        asset = SimpleNamespace(
            uid=asset_uid,
            unique_identifier="BTC/USDT__BINANCE",
            asset_type="currency_spot",
        )

        class FakeAssetCategory:
            @staticmethod
            def get_by_unique_identifier(unique_identifier: str) -> SimpleNamespace | None:
                if unique_identifier == "BINANCE__SPOT_PAIRS__USDT":
                    return SimpleNamespace(uid=category_uid)
                return None

        class FakeMembership:
            @staticmethod
            def filter(*, category_uid: uuid.UUID, limit: int) -> list[SimpleNamespace]:
                return [SimpleNamespace(asset_uid=asset_uid)]

        with (
            patch("src.assets.binance_spot_scope.create_spot_markets_runtime"),
            patch(
                "src.assets.binance_spot_scope._load_msm_assets_api",
                return_value=(object(), FakeAssetCategory, FakeMembership),
            ),
            patch(
                "src.assets.binance_spot_scope._query_spot_assets_by_uid",
                return_value={asset_uid: asset},
            ),
        ):
            assets = resolve_spot_assets_from_category_unique_identifier(
                "BINANCE__SPOT_PAIRS__USDT"
            )

        self.assertEqual(assets, [asset])

    def test_bars_nodes_use_ms_markets_asset_indexed_foundation(self) -> None:
        self.assertTrue(issubclass(BinanceBarsBaseConfig, AssetIndexedDataNodeConfiguration))
        self.assertTrue(issubclass(BaseBinanceBarsNode, AssetIndexedDataNode))

    def test_spot_category_resolution_uses_ms_markets_for_spot_categories(self) -> None:
        asset = SimpleNamespace(
            uid=uuid.uuid4(),
            unique_identifier="BTC/USDT__BINANCE",
            asset_type="currency_spot",
        )
        node = BaseBinanceBarsNode.__new__(BaseBinanceBarsNode)

        with patch(
            "src.data_nodes.binance_bars.resolve_spot_assets_from_category_unique_identifier",
            return_value=[asset],
        ) as resolve_mock:
            assets = node._load_assets_from_category_unique_identifier(
                "BINANCE__SPOT_PAIRS__USDT"
            )

        resolve_mock.assert_called_once_with("BINANCE__SPOT_PAIRS__USDT")
        self.assertEqual(assets, [asset])

    def test_load_spot_characteristics_by_asset_identity_uses_shared_lookup_helper(self) -> None:
        asset_uid = uuid.uuid4()
        asset = SimpleNamespace(
            uid=asset_uid,
            unique_identifier="BTC/USDT__BINANCE",
            asset_type="currency_spot",
        )
        node = BaseBinanceBarsNode.__new__(BaseBinanceBarsNode)
        row = SimpleNamespace(
            asset_uid=asset_uid,
            asset_unique_identifier="BTC/USDT__BINANCE",
            venue=BINANCE_VENUE,
            market_type=BINANCE_MARKET_TYPE,
            asset_kind="spot",
            binance_symbol="BTCUSDT",
        )
        lookup = BinanceSpotAssetCharacteristicsLookup()

        with (
            patch(
                "src.data_nodes.binance_bars.load_binance_spot_asset_characteristics_lookup",
                return_value=lookup,
            ) as load_lookup_mock,
            patch(
                "src.data_nodes.binance_bars.resolve_binance_spot_asset_characteristics_by_identity",
                return_value=row,
            ) as resolve_mock,
        ):
            rows = node._load_spot_characteristics_by_asset_identity([asset])

        self.assertEqual(rows, {"BTC/USDT__BINANCE": row})
        load_lookup_mock.assert_called_once_with(
            asset_uids=[asset_uid],
            asset_unique_identifiers=["BTC/USDT__BINANCE"],
        )
        resolve_mock.assert_called_once_with(
            asset_uid=asset_uid,
            asset_unique_identifier="BTC/USDT__BINANCE",
            lookup=lookup,
        )

    def test_get_asset_list_preserves_migrated_spot_scope_assets(self) -> None:
        asset_uid = uuid.uuid4()
        asset = SimpleNamespace(
            uid=asset_uid,
            unique_identifier="BTC/USDT__BINANCE",
            asset_type="currency_spot",
        )
        node = BaseBinanceBarsNode.__new__(BaseBinanceBarsNode)
        node.binance_bars_config = SimpleNamespace(
            asset_list=[asset],
            asset_category_unique_identifier=None,
        )
        node._asset_bindings = None
        node._spot_characteristics_by_unique_identifier = None

        with (
            patch.object(
                node,
                "validate_asset_list",
                side_effect=lambda assets, allow_empty=False: list(assets),
            ),
            patch.object(
                node,
                "_load_spot_characteristics_by_asset_identity",
                return_value={"BTC/USDT__BINANCE": SimpleNamespace()},
            ) as load_mock,
            patch.object(
                node,
                "_build_asset_binding",
                return_value=BinanceAssetBinding(
                    asset=asset,
                    unique_identifier="BTC/USDT__BINANCE",
                    binance_symbol="BTCUSDT",
                    source_kind=SPOT_SOURCE_KIND,
                    venue=BINANCE_VENUE,
                    market_type=BINANCE_MARKET_TYPE,
                    asset_kind="spot",
                ),
            ),
        ):
            assets = node.get_asset_list()

        self.assertEqual(assets, [asset])
        load_mock.assert_called_once_with([asset])

    def test_ms_markets_spot_asset_binding_preserves_unique_identifier_contract(self) -> None:
        asset = SimpleNamespace(
            uid=uuid.uuid4(),
            unique_identifier="BTC/USDT__BINANCE",
            asset_type="currency_spot",
        )
        node = BaseBinanceBarsNode.__new__(BaseBinanceBarsNode)
        node._characteristics_by_unique_identifier = {}

        with patch.object(
            node,
            "_get_spot_characteristics",
            return_value=SimpleNamespace(
                asset_unique_identifier="BTC/USDT__BINANCE",
                venue=BINANCE_VENUE,
                market_type=BINANCE_MARKET_TYPE,
                asset_kind="spot",
                binance_symbol="BTCUSDT",
            ),
        ) as characteristics_mock:
            binding = node._build_asset_binding(asset)

        self.assertIs(binding.asset, asset)
        self.assertEqual(binding.unique_identifier, "BTC/USDT__BINANCE")
        self.assertEqual(binding.binance_symbol, "BTCUSDT")
        self.assertEqual(binding.source_kind, SPOT_SOURCE_KIND)
        self.assertEqual(binding.venue, BINANCE_VENUE)
        self.assertEqual(binding.market_type, BINANCE_MARKET_TYPE)
        self.assertEqual(binding.asset_kind, "spot")
        characteristics_mock.assert_called_once_with(
            "BTC/USDT__BINANCE",
            asset_uid=asset.uid,
        )

    def test_ms_markets_spot_asset_binding_accepts_string_asset_scope(self) -> None:
        node = BaseBinanceBarsNode.__new__(BaseBinanceBarsNode)

        with patch.object(
            node,
            "_get_spot_characteristics",
            return_value=SimpleNamespace(
                asset_unique_identifier="BTC/USDT__BINANCE",
                venue=BINANCE_VENUE,
                market_type=BINANCE_MARKET_TYPE,
                asset_kind="spot",
                binance_symbol="BTCUSDT",
            ),
        ) as characteristics_mock:
            binding = node._build_asset_binding("BTC/USDT__BINANCE")

        self.assertEqual(binding.asset, "BTC/USDT__BINANCE")
        self.assertEqual(binding.unique_identifier, "BTC/USDT__BINANCE")
        self.assertEqual(binding.binance_symbol, "BTCUSDT")
        characteristics_mock.assert_called_once_with(
            "BTC/USDT__BINANCE",
            asset_uid=None,
        )

    def test_binance_characteristics_binding_accepts_string_asset_scope(self) -> None:
        node = BaseBinanceBarsNode.__new__(BaseBinanceBarsNode)

        binding = node._build_asset_binding_from_characteristics(
            "BTC/USDT__BINANCE",
            "BTC/USDT__BINANCE",
            SimpleNamespace(
                venue=BINANCE_VENUE,
                market_type=BINANCE_MARKET_TYPE,
                asset_kind="spot",
                binance_symbol="BTCUSDT",
            ),
        )

        self.assertEqual(binding.asset, "BTC/USDT__BINANCE")
        self.assertEqual(binding.unique_identifier, "BTC/USDT__BINANCE")
        self.assertEqual(binding.binance_symbol, "BTCUSDT")
        self.assertEqual(binding.source_kind, SPOT_SOURCE_KIND)

    def test_binance_characteristics_binding_does_not_mutate_asset_snapshot(self) -> None:
        node = BaseBinanceBarsNode.__new__(BaseBinanceBarsNode)
        asset = SimpleNamespace(
            uid=uuid.uuid4(),
            unique_identifier="BTC/USDT__BINANCE",
            asset_type="currency_spot",
        )

        binding = node._build_asset_binding_from_characteristics(
            asset,
            "BTC/USDT__BINANCE",
            SimpleNamespace(
                venue=BINANCE_VENUE,
                market_type=BINANCE_MARKET_TYPE,
                asset_kind="spot",
                binance_symbol="BTCUSDT",
            ),
        )

        self.assertIs(binding.asset, asset)
        self.assertFalse(hasattr(asset, "current_snapshot"))

    def test_ms_markets_spot_asset_binding_fails_without_sidecar_symbol(self) -> None:
        asset = SimpleNamespace(
            uid=uuid.uuid4(),
            unique_identifier="BTC/USDT__BINANCE",
            asset_type="currency_spot",
        )
        node = BaseBinanceBarsNode.__new__(BaseBinanceBarsNode)
        node._characteristics_by_unique_identifier = {}

        with patch.object(
            node,
            "_get_spot_characteristics",
            return_value=SimpleNamespace(
                asset_unique_identifier="BTC/USDT__BINANCE",
                venue=BINANCE_VENUE,
                market_type=BINANCE_MARKET_TYPE,
                asset_kind="spot",
                binance_symbol=None,
            ),
        ):
            with self.assertRaisesRegex(ValueError, "missing binance_symbol"):
                node._build_asset_binding(asset)


if __name__ == "__main__":
    unittest.main()
