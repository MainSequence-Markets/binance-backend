from __future__ import annotations

import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.assets.binance_asset_characteristics import (
    BinanceAssetCharacteristics,
    write_binance_spot_asset_characteristics,
)
from src.assets.binance_spot import (
    BinanceSpotRegistrationResolution,
    _query_existing_assets_by_unique_identifier,
    _resolve_existing_spot_pairs,
    build_spot_registration_plan_for_symbols,
    register_binance_spot_assets,
    resolve_binance_spot_registration_plan,
)
from src.assets.binance_spot_source import BinanceSpotSymbol


def _spot_symbol(symbol: str, *, base_asset: str, quote_asset: str) -> BinanceSpotSymbol:
    return BinanceSpotSymbol.model_validate(
        {
            "symbol": symbol,
            "status": "TRADING",
            "baseAsset": base_asset,
            "quoteAsset": quote_asset,
            "baseAssetPrecision": 8,
            "quoteAssetPrecision": 8,
            "isSpotTradingAllowed": True,
            "isMarginTradingAllowed": False,
            "permissions": ["SPOT"],
            "permissionSets": [["SPOT"]],
        }
    )


def _asset_row(unique_identifier: str, asset_type: str) -> SimpleNamespace:
    return SimpleNamespace(
        unique_identifier=unique_identifier,
        asset_type=asset_type,
        uid=uuid.uuid4(),
    )


def _sidecar_row(
    *,
    asset_uid: uuid.UUID,
    asset_unique_identifier: str,
    asset_kind: str,
    binance_symbol: str | None,
    display_symbol: str,
) -> SimpleNamespace:
    return SimpleNamespace(
        asset_uid=asset_uid,
        asset_unique_identifier=asset_unique_identifier,
        asset_family="spot",
        venue="BINANCE",
        market_type="SPOT",
        asset_kind=asset_kind,
        binance_symbol=binance_symbol,
        display_symbol=display_symbol,
        status="TRADING" if asset_kind == "spot" else None,
        base_asset_unique_identifier="BTC__BINANCE" if asset_kind == "spot" else None,
        quote_asset_unique_identifier="USDT__BINANCE" if asset_kind == "spot" else None,
        margin_asset_unique_identifier=None,
        underlying_index_unique_identifier=None,
        futures_type=None,
        pair=None,
        contract_type=None,
        maturity_code=None,
        contract_size=None,
        spot_reference_unique_identifier=None,
        is_spot_trading_allowed=True if asset_kind == "spot" else None,
        is_margin_trading_allowed=False if asset_kind == "spot" else None,
    )


class BinanceSpotRegistrationTests(unittest.TestCase):
    def test_build_spot_registration_plan_generates_stable_binance_unique_identifiers(self) -> None:
        plan = build_spot_registration_plan_for_symbols(
            [_spot_symbol("btcusdt", base_asset="btc", quote_asset="usdt")]
        )

        self.assertEqual(
            [currency.unique_identifier for currency in plan.currencies],
            ["BTC__BINANCE", "USDT__BINANCE"],
        )
        self.assertEqual(
            [pair.unique_identifier for pair in plan.spot_pairs],
            ["BTC/USDT__BINANCE"],
        )
        self.assertEqual(
            plan.spot_pairs[0].base_asset_unique_identifier,
            "BTC__BINANCE",
        )
        self.assertEqual(
            plan.spot_pairs[0].quote_asset_unique_identifier,
            "USDT__BINANCE",
        )

    def test_query_existing_assets_by_unique_identifier_uses_markets_search(self) -> None:
        rows = [
            {
                "uid": str(uuid.uuid4()),
                "unique_identifier": "BTC__BINANCE",
                "asset_type": "currency",
            },
            {
                "uid": str(uuid.uuid4()),
                "unique_identifier": "USDT__BINANCE",
                "asset_type": "currency",
            },
        ]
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
            in_filters: dict[str, list[str]],
            limit: int,
        ) -> dict[str, object]:
            search_calls.append(
                {
                    "context": context,
                    "model": model,
                    "in_filters": in_filters,
                    "limit": limit,
                }
            )
            return {"rows": rows}

        with (
            patch("src.assets.binance_spot.create_spot_markets_runtime"),
            patch(
                "src.assets.binance_spot._load_msm_assets_api",
                return_value=(FakeAsset, object(), object()),
            ),
            patch(
                "src.assets.binance_spot._load_msm_query_helpers",
                return_value=(lambda result: result["rows"], fake_search_model),
            ),
        ):
            existing_assets = _query_existing_assets_by_unique_identifier(
                ["BTC__BINANCE", "USDT__BINANCE"]
            )

        self.assertEqual(set(existing_assets.keys()), {"BTC__BINANCE", "USDT__BINANCE"})
        self.assertEqual(
            search_calls,
            [
                {
                    "context": "CTX",
                    "model": FakeAsset.__table__,
                    "in_filters": {
                        "unique_identifier": ["BTC__BINANCE", "USDT__BINANCE"]
                    },
                    "limit": 500,
                }
            ],
        )

    def test_resolve_binance_spot_registration_plan_reports_wrong_existing_asset_type(self) -> None:
        plan = build_spot_registration_plan_for_symbols(
            [_spot_symbol("BTCUSDT", base_asset="BTC", quote_asset="USDT")]
        )
        existing_assets = {
            "BTC__BINANCE": _asset_row("BTC__BINANCE", "currency_spot"),
            "USDT__BINANCE": _asset_row("USDT__BINANCE", "currency"),
            "BTC/USDT__BINANCE": _asset_row("BTC/USDT__BINANCE", "currency_spot"),
        }

        with patch(
            "src.assets.binance_spot._query_existing_assets_by_unique_identifier",
            return_value=existing_assets,
        ), patch(
            "src.assets.binance_spot._resolve_existing_spot_pairs",
            return_value=({}, plan.spot_pairs, {}),
        ):
            resolution = resolve_binance_spot_registration_plan(plan)

        self.assertTrue(resolution.has_conflicts)
        self.assertEqual(
            resolution.conflicting_assets_by_unique_identifier["BTC__BINANCE"]["reason"],
            "existing_asset_has_wrong_asset_type",
        )
        self.assertEqual(
            resolution.conflicting_assets_by_unique_identifier["BTC__BINANCE"][
                "expected_asset_type"
            ],
            "currency",
        )
        self.assertIn("USDT__BINANCE", resolution.existing_currency_uids_by_unique_identifier)
        self.assertEqual(resolution.existing_spot_pair_uids_by_unique_identifier, {})

    def test_resolve_existing_spot_pairs_reports_relation_with_different_unique_identifier(self) -> None:
        plan = build_spot_registration_plan_for_symbols(
            [_spot_symbol("BTCUSDT", base_asset="BTC", quote_asset="USDT")]
        )
        btc_currency = _asset_row("BTC__BINANCE", "currency")
        usdt_currency = _asset_row("USDT__BINANCE", "currency")
        different_pair_asset = _asset_row("XBT/USDT__BINANCE", "currency_spot")

        with (
            patch(
                "src.assets.binance_spot._query_currency_spot_details_by_asset_uid",
                return_value={},
            ),
            patch(
                "src.assets.binance_spot._query_currency_spot_details_by_relation",
                return_value=[
                    {
                        "asset_uid": str(different_pair_asset.uid),
                        "base_currency_uid": str(btc_currency.uid),
                        "quote_currency_uid": str(usdt_currency.uid),
                    }
                ],
            ),
            patch(
                "src.assets.binance_spot._query_assets_by_uid",
                return_value={different_pair_asset.uid: different_pair_asset},
            ),
        ):
            existing_pairs, missing_pairs, conflicts = _resolve_existing_spot_pairs(
                spot_pairs=plan.spot_pairs,
                existing_currency_assets_by_unique_identifier={
                    "BTC__BINANCE": btc_currency,
                    "USDT__BINANCE": usdt_currency,
                },
                existing_pair_assets_by_unique_identifier={},
            )

        self.assertEqual(existing_pairs, {})
        self.assertEqual(missing_pairs, [])
        self.assertEqual(
            conflicts["BTC/USDT__BINANCE"]["reason"],
            "equivalent_currency_spot_exists_with_different_unique_identifier",
        )
        self.assertEqual(
            conflicts["BTC/USDT__BINANCE"]["existing_unique_identifier"],
            "XBT/USDT__BINANCE",
        )

    def test_resolve_existing_spot_pairs_reports_mismatched_existing_pair_relation(self) -> None:
        plan = build_spot_registration_plan_for_symbols(
            [_spot_symbol("BTCUSDT", base_asset="BTC", quote_asset="USDT")]
        )
        btc_currency = _asset_row("BTC__BINANCE", "currency")
        usdt_currency = _asset_row("USDT__BINANCE", "currency")
        wrong_quote_currency = _asset_row("USDC__BINANCE", "currency")
        existing_pair_asset = _asset_row("BTC/USDT__BINANCE", "currency_spot")

        with (
            patch(
                "src.assets.binance_spot._query_currency_spot_details_by_asset_uid",
                return_value={
                    existing_pair_asset.uid: {
                        "asset_uid": str(existing_pair_asset.uid),
                        "base_currency_uid": str(btc_currency.uid),
                        "quote_currency_uid": str(wrong_quote_currency.uid),
                    }
                },
            ),
            patch(
                "src.assets.binance_spot._query_currency_spot_details_by_relation",
                return_value=[],
            ),
            patch(
                "src.assets.binance_spot._query_assets_by_uid",
                return_value={
                    btc_currency.uid: btc_currency,
                    wrong_quote_currency.uid: wrong_quote_currency,
                },
            ),
        ):
            existing_pairs, missing_pairs, conflicts = _resolve_existing_spot_pairs(
                spot_pairs=plan.spot_pairs,
                existing_currency_assets_by_unique_identifier={
                    "BTC__BINANCE": btc_currency,
                    "USDT__BINANCE": usdt_currency,
                },
                existing_pair_assets_by_unique_identifier={
                    "BTC/USDT__BINANCE": existing_pair_asset
                },
            )

        self.assertEqual(existing_pairs, {})
        self.assertEqual(missing_pairs, [])
        self.assertEqual(
            conflicts["BTC/USDT__BINANCE"]["reason"],
            "existing_currency_spot_relation_mismatch",
        )
        self.assertEqual(
            conflicts["BTC/USDT__BINANCE"]["expected_quote_currency_unique_identifier"],
            "USDT__BINANCE",
        )
        self.assertEqual(
            conflicts["BTC/USDT__BINANCE"]["actual_quote_currency_unique_identifier"],
            "USDC__BINANCE",
        )

    def test_register_binance_spot_assets_upserts_currency_assets_and_currency_spot_pairs(self) -> None:
        plan = build_spot_registration_plan_for_symbols(
            [_spot_symbol("BTCUSDT", base_asset="BTC", quote_asset="USDT")]
        )
        resolution = BinanceSpotRegistrationResolution(
            missing_currencies=plan.currencies,
            missing_spot_pairs=plan.spot_pairs,
        )

        currency_rows: dict[str, SimpleNamespace] = {}
        pair_calls: list[dict[str, object]] = []

        def fake_asset_upsert(*, unique_identifier: str, asset_type: str) -> SimpleNamespace:
            row = _asset_row(unique_identifier, asset_type)
            currency_rows[unique_identifier] = row
            return row

        def fake_currency_spot_upsert(
            *,
            unique_identifier: str,
            base_currency_uid: uuid.UUID,
            quote_currency_uid: uuid.UUID,
        ) -> SimpleNamespace:
            pair_calls.append(
                {
                    "unique_identifier": unique_identifier,
                    "base_currency_uid": base_currency_uid,
                    "quote_currency_uid": quote_currency_uid,
                }
            )
            return SimpleNamespace(
                unique_identifier=unique_identifier,
                uid=uuid.uuid4(),
                asset_type="currency_spot",
                base_currency_uid=base_currency_uid,
                quote_currency_uid=quote_currency_uid,
            )

        snapshots_mock = Mock()
        with (
            patch("src.assets.binance_spot.create_spot_markets_runtime"),
            patch(
                "src.assets.binance_spot._resolve_existing_spot_pairs",
                return_value=({}, plan.spot_pairs, {}),
            ),
            patch("src.assets.binance_spot.write_binance_spot_asset_characteristics") as writer_mock,
            patch(
                "src.assets.msm_asset_registry.query_msm_assets_by_unique_identifier",
                return_value={},
            ),
            patch(
                "src.assets.msm_asset_registry.publish_msm_asset_registration_snapshots",
                new=snapshots_mock,
            ),
            patch(
                "src.assets.msm_asset_registry._load_msm_currency_spot_api",
                return_value=SimpleNamespace(upsert=fake_currency_spot_upsert),
            ),
            patch("msm.api.assets.AssetType.upsert") as asset_type_upsert_mock,
            patch("msm.api.assets.Asset.upsert", side_effect=fake_asset_upsert),
        ):
            writer_mock.side_effect = lambda **kwargs: {
                "BTC__BINANCE": _sidecar_row(
                    asset_uid=kwargs["currencies_by_unique_identifier"]["BTC__BINANCE"].uid,
                    asset_unique_identifier="BTC__BINANCE",
                    asset_kind="currency",
                    binance_symbol=None,
                    display_symbol="BTC",
                ),
                "USDT__BINANCE": _sidecar_row(
                    asset_uid=kwargs["currencies_by_unique_identifier"]["USDT__BINANCE"].uid,
                    asset_unique_identifier="USDT__BINANCE",
                    asset_kind="currency",
                    binance_symbol=None,
                    display_symbol="USDT",
                ),
                "BTC/USDT__BINANCE": _sidecar_row(
                    asset_uid=kwargs["spot_pairs_by_unique_identifier"]["BTC/USDT__BINANCE"].uid,
                    asset_unique_identifier="BTC/USDT__BINANCE",
                    asset_kind="spot",
                    binance_symbol="BTCUSDT",
                    display_symbol="BTC/USDT",
                ),
            }
            results = register_binance_spot_assets(
                plan=plan,
                registration_resolution=resolution,
            )

        asset_type_upsert_mock.assert_called_once_with(
            asset_type="currency",
            display_name="Currency",
            description="Currency asset.",
        )
        self.assertEqual(
            pair_calls,
            [
                {
                    "unique_identifier": "BTC/USDT__BINANCE",
                    "base_currency_uid": currency_rows["BTC__BINANCE"].uid,
                    "quote_currency_uid": currency_rows["USDT__BINANCE"].uid,
                }
            ],
        )
        self.assertEqual(
            set(results["currencies"].keys()),
            {"BTC__BINANCE", "USDT__BINANCE"},
        )
        self.assertEqual(
            set(results["spot_pairs"].keys()),
            {"BTC/USDT__BINANCE"},
        )
        self.assertEqual(
            results["currencies"]["BTC__BINANCE"].current_snapshot.name,
            "BTC",
        )
        self.assertEqual(
            results["spot_pairs"]["BTC/USDT__BINANCE"].current_snapshot.name,
            "BTCUSDT",
        )
        self.assertEqual(
            results["spot_pairs"]["BTC/USDT__BINANCE"].current_snapshot.ticker,
            "BTCUSDT",
        )
        writer_mock.assert_called_once()
        self.assertEqual(snapshots_mock.call_count, 2)
        currency_snapshot_call = snapshots_mock.call_args_list[0]
        pair_snapshot_call = snapshots_mock.call_args_list[1]
        self.assertEqual(currency_snapshot_call.kwargs["time_index"], plan.generated_at)
        self.assertEqual(pair_snapshot_call.kwargs["time_index"], plan.generated_at)
        self.assertEqual(
            [
                {
                    "asset_identifier": definition.unique_identifier,
                    **definition.snapshot,
                }
                for definition in currency_snapshot_call.args[0]
            ],
            [
                {
                    "asset_identifier": "BTC__BINANCE",
                    "symbol": "BTC",
                    "exchange_code": "BINANCE",
                    "asset_ticker_group_id": "BTC",
                },
                {
                    "asset_identifier": "USDT__BINANCE",
                    "symbol": "USDT",
                    "exchange_code": "BINANCE",
                    "asset_ticker_group_id": "USDT",
                },
            ],
        )
        self.assertEqual(
            [
                {
                    "asset_identifier": definition.unique_identifier,
                    **definition.snapshot,
                }
                for definition in pair_snapshot_call.args[0]
            ],
            [
                {
                    "asset_identifier": "BTC/USDT__BINANCE",
                    "symbol": "BTCUSDT",
                    "exchange_code": "BINANCE",
                    "asset_ticker_group_id": "BTC",
                },
            ],
        )

    def test_register_binance_spot_assets_aborts_on_detected_conflicts_before_writes(self) -> None:
        plan = build_spot_registration_plan_for_symbols(
            [_spot_symbol("BTCUSDT", base_asset="BTC", quote_asset="USDT")]
        )
        resolution = BinanceSpotRegistrationResolution(
            conflicting_assets_by_unique_identifier={
                "BTC/USDT__BINANCE": {
                    "reason": "existing_currency_spot_relation_mismatch",
                }
            }
        )

        with patch("msm.api.assets.Asset.upsert") as asset_upsert_mock:
            with self.assertRaisesRegex(
                RuntimeError,
                "Conflicting existing ms-markets spot assets were found",
            ):
                register_binance_spot_assets(
                    plan=plan,
                    registration_resolution=resolution,
                )

        asset_upsert_mock.assert_not_called()

    def test_write_binance_spot_asset_characteristics_upserts_one_row_per_registered_asset(self) -> None:
        plan = build_spot_registration_plan_for_symbols(
            [_spot_symbol("BTCUSDT", base_asset="BTC", quote_asset="USDT")]
        )
        btc_asset = _asset_row("BTC__BINANCE", "currency")
        usdt_asset = _asset_row("USDT__BINANCE", "currency")
        pair_asset = _asset_row("BTC/USDT__BINANCE", "currency_spot")
        upsert_calls: list[dict[str, object]] = []

        def fake_upsert_model(
            context: object,
            *,
            model: object,
            values: dict[str, object],
            conflict_columns: tuple[str, ...],
        ) -> dict[str, object]:
            upsert_calls.append(
                {
                    "context": context,
                    "model": model,
                    "values": values,
                    "conflict_columns": conflict_columns,
                }
            )
            return {"rows": [values]}

        context = object()
        with (
            patch(
                "src.assets.binance_asset_characteristics.ensure_binance_asset_characteristics_context",
                return_value=context,
            ),
            patch(
                "src.assets.binance_asset_characteristics.upsert_model",
                side_effect=fake_upsert_model,
            ),
        ):
            written_rows = write_binance_spot_asset_characteristics(
                plan=plan,
                currencies_by_unique_identifier={
                    "BTC__BINANCE": btc_asset,
                    "USDT__BINANCE": usdt_asset,
                },
                spot_pairs_by_unique_identifier={
                    "BTC/USDT__BINANCE": pair_asset,
                },
            )

        self.assertEqual(BinanceAssetCharacteristics.__upsert_keys__, ("asset_uid",))
        self.assertEqual(len(upsert_calls), 3)
        self.assertEqual(
            [call["values"]["asset_unique_identifier"] for call in upsert_calls],
            ["BTC__BINANCE", "USDT__BINANCE", "BTC/USDT__BINANCE"],
        )
        self.assertTrue(
            all(call["conflict_columns"] == ("asset_uid",) for call in upsert_calls)
        )
        self.assertEqual(
            upsert_calls[-1]["values"]["binance_symbol"],
            "BTCUSDT",
        )
        self.assertEqual(
            upsert_calls[-1]["values"]["base_asset_unique_identifier"],
            "BTC__BINANCE",
        )
        self.assertEqual(
            upsert_calls[-1]["values"]["quote_asset_unique_identifier"],
            "USDT__BINANCE",
        )
        self.assertEqual(
            written_rows["BTC/USDT__BINANCE"].asset_uid,
            pair_asset.uid,
        )


if __name__ == "__main__":
    unittest.main()
