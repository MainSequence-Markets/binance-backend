from __future__ import annotations

import datetime as dt
import unittest
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.assets.binance_asset_characteristics import (
    write_binance_futures_asset_characteristics,
)
from src.assets.binance_futures_msm import (
    BinanceFuturesRegistrationResolution,
    _future_relation_key_from_payload,
    _future_relation_key_from_row,
    build_binance_underlying_index_definition,
    build_binance_underlying_index_unique_identifier,
    build_future_upsert_payload,
    register_binance_futures_assets,
    resolve_registered_futures_assets_by_unique_identifier,
    shared_currency_reference_unique_identifier,
)
from src.settings import BINANCE_COINM_FUTURES_TYPE, BINANCE_FUTURES_TYPE


def _pricing(futures_type: str, asset_kind: str) -> SimpleNamespace:
    return SimpleNamespace(
        futures_type=futures_type,
        asset_kind=SimpleNamespace(value=asset_kind),
    )


def _contract(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "symbol": "BTCUSDT",
        "pair": "BTCUSDT",
        "status": "TRADING",
        "unique_identifier": "BTC/USDT__BINANCE_FUTURES",
        "base_asset_symbol": "BTC",
        "quote_asset_symbol": "USDT",
        "margin_asset_symbol": "USDT",
        "contract_type": "PERPETUAL",
        "delivery_date": None,
        "onboard_date": dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
        "underlying_type": "COIN",
        "underlying_sub_type": ["PoW"],
        "spot_reference_unique_identifier": "BTC/USDT__BINANCE",
        "pricing_configuration": _pricing(BINANCE_FUTURES_TYPE, "usdm_future"),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _sidecar_row(
    *,
    asset_uid: uuid.UUID,
    asset_unique_identifier: str,
) -> SimpleNamespace:
    return SimpleNamespace(
        asset_uid=asset_uid,
        asset_unique_identifier=asset_unique_identifier,
        asset_family="usdm_futures",
        venue="BINANCE_FUTURES",
        market_type="USDM_FUTURES",
        asset_kind="usdm_future",
        binance_symbol="BTCUSDT",
        display_symbol="BTC/USDT",
        status="TRADING",
        base_asset_unique_identifier="BTC__BINANCE",
        quote_asset_unique_identifier="USDT__BINANCE",
        margin_asset_unique_identifier="USDT__BINANCE",
        underlying_index_unique_identifier="BTC/USDT__BINANCE_INDEX",
        futures_type=BINANCE_FUTURES_TYPE,
        pair="BTCUSDT",
        contract_type="PERPETUAL",
        maturity_code=None,
        contract_size=None,
        spot_reference_unique_identifier="BTC/USDT__BINANCE",
        is_spot_trading_allowed=None,
        is_margin_trading_allowed=None,
    )


class BinanceFuturesMsmTests(unittest.TestCase):
    def test_underlying_index_identifier_is_stable_from_base_and_quote(self) -> None:
        self.assertEqual(
            build_binance_underlying_index_unique_identifier("btc", "usdt"),
            "BTC/USDT__BINANCE_INDEX",
        )
        definition = build_binance_underlying_index_definition(_contract())
        self.assertEqual(definition.unique_identifier, "BTC/USDT__BINANCE_INDEX")
        self.assertEqual(
            definition.metadata_json,
            {
                "pair": "BTCUSDT",
                "base_asset_symbol": "BTC",
                "quote_asset_symbol": "USDT",
            },
        )

    def test_shared_currency_reference_uses_spot_currency_identity(self) -> None:
        self.assertEqual(
            shared_currency_reference_unique_identifier("usdt"),
            "USDT__BINANCE",
        )

    def test_usdm_perpetual_maps_to_linear_future_payload(self) -> None:
        currency_uid = uuid.uuid4()
        index_uid = uuid.uuid4()
        payload = build_future_upsert_payload(
            _contract(),
            currency_assets_by_unique_identifier={
                "USDT__BINANCE": SimpleNamespace(uid=currency_uid),
            },
            indexes_by_unique_identifier={
                "BTC/USDT__BINANCE_INDEX": SimpleNamespace(uid=index_uid),
            },
        )

        self.assertEqual(payload["unique_identifier"], "BTC/USDT__BINANCE_FUTURES")
        self.assertEqual(payload["kind"], "PERPETUAL")
        self.assertEqual(payload["underlying_index_uid"], index_uid)
        self.assertEqual(payload["settlement_asset"], currency_uid)
        self.assertEqual(payload["margin_asset"], currency_uid)
        self.assertEqual(payload["settlement_model"], "LINEAR")
        self.assertEqual(payload["settlement_method"], "CASH")
        self.assertEqual(payload["contract_size"], Decimal("1"))
        self.assertEqual(payload["contract_unit"], "BTC")
        self.assertIsNone(payload["expires_at"])

    def test_coinm_contract_size_maps_to_inverse_quote_unit_contract(self) -> None:
        currency_uid = uuid.uuid4()
        index_uid = uuid.uuid4()
        payload = build_future_upsert_payload(
            _contract(
                symbol="BTCUSD_PERP",
                pair="BTCUSD",
                unique_identifier="BTC/USD__BINANCE_COIN_FUTURES",
                quote_asset_symbol="USD",
                margin_asset_symbol="BTC",
                contract_size=100,
                pricing_configuration=_pricing(
                    BINANCE_COINM_FUTURES_TYPE,
                    "coinm_perpetual",
                ),
            ),
            currency_assets_by_unique_identifier={
                "BTC__BINANCE": SimpleNamespace(uid=currency_uid),
            },
            indexes_by_unique_identifier={
                "BTC/USD__BINANCE_INDEX": SimpleNamespace(uid=index_uid),
            },
        )

        self.assertEqual(payload["settlement_model"], "INVERSE")
        self.assertEqual(payload["contract_size"], Decimal("100"))
        self.assertEqual(payload["contract_unit"], "USD")
        self.assertEqual(payload["quote_unit"], "USD")

    def test_a_registered_contract_size_is_compared_by_value(self) -> None:
        # The table pads the size to its own scale, which is no change of the contract.
        terms = {
            "kind": "PERPETUAL",
            "underlying_index_uid": uuid.UUID(int=1),
            "quote_unit": "USDT",
            "settlement_asset": uuid.UUID(int=2),
            "margin_asset": uuid.UUID(int=2),
            "settlement_model": "LINEAR",
            "settlement_method": "CASH",
            "contract_size": Decimal("1"),
            "contract_unit": "BTC",
        }
        planned = _future_relation_key_from_payload(terms)

        self.assertEqual(
            planned, _future_relation_key_from_row({**terms, "contract_size": "1.000000000000"})
        )
        self.assertNotEqual(
            planned, _future_relation_key_from_row({**terms, "contract_size": "10"})
        )

    def test_resolve_registered_futures_assets_rejects_wrong_asset_type(self) -> None:
        with patch(
            "src.assets.binance_futures_msm._query_existing_assets_by_unique_identifier",
            return_value={
                "BTC/USDT__BINANCE_FUTURES": SimpleNamespace(
                    unique_identifier="BTC/USDT__BINANCE_FUTURES",
                    asset_type="currency_spot",
                )
            },
        ):
            with self.assertRaisesRegex(ValueError, "asset_type='future'"):
                resolve_registered_futures_assets_by_unique_identifier(
                    ["BTC/USDT__BINANCE_FUTURES"]
                )

    def test_register_binance_futures_assets_upserts_currency_index_future_and_sidecar(self) -> None:
        contract = _contract()
        plan = SimpleNamespace(
            generated_at=dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
            futures_type=BINANCE_FUTURES_TYPE,
            perpetuals=[contract],
            delivery_futures=[],
        )
        currency_uid = uuid.uuid4()
        index_uid = uuid.uuid4()
        future_uid = uuid.uuid4()
        currency = SimpleNamespace(
            uid=currency_uid,
            unique_identifier="USDT__BINANCE",
            asset_type="currency",
        )
        index = SimpleNamespace(
            uid=index_uid,
            unique_identifier="BTC/USDT__BINANCE_INDEX",
        )
        future = SimpleNamespace(
            uid=future_uid,
            unique_identifier="BTC/USDT__BINANCE_FUTURES",
            asset_type="future",
        )
        asset_type_api = SimpleNamespace(upsert_many=Mock())
        asset_api = SimpleNamespace(upsert_many=Mock(return_value=[currency]))
        index_api = SimpleNamespace(upsert_many=Mock(return_value=[index]))
        index_type_api = SimpleNamespace(upsert=Mock())
        future_api = SimpleNamespace(upsert_many=Mock(return_value=[future]))
        resolution = BinanceFuturesRegistrationResolution(
            missing_currency_unique_identifiers=["USDT__BINANCE"],
            missing_indexes=[build_binance_underlying_index_definition(contract)],
            missing_futures=[contract],
        )

        snapshots_mock = Mock()
        with (
            patch("src.assets.binance_futures_msm.create_futures_markets_runtime"),
            patch(
                "src.assets.binance_futures_msm._load_msm_apis",
                return_value=(asset_api, asset_type_api, future_api, index_api),
            ),
            patch(
                "src.assets.msm_asset_registry._load_msm_assets_api",
                return_value=(asset_api, asset_type_api),
            ),
            patch(
                "src.assets.msm_asset_registry.query_msm_assets_by_unique_identifier",
                return_value={},
            ),
            patch(
                "src.assets.msm_asset_registry.publish_msm_asset_registration_snapshots",
                new=snapshots_mock,
            ),
            patch(
                "src.assets.msm_asset_registry._load_msm_future_api",
                return_value=future_api,
            ),
            patch(
                "src.assets.msm_asset_registry._load_msm_index_api",
                return_value=index_api,
            ),
            patch(
                "src.assets.msm_asset_registry._load_msm_index_type_api",
                return_value=index_type_api,
            ),
            patch("src.assets.msm_asset_registry._link_trading_calendar") as link_mock,
            patch(
                "src.assets.binance_asset_characteristics.write_binance_futures_asset_characteristics"
            ) as sidecar_mock,
        ):
            sidecar_mock.return_value = {
                "BTC/USDT__BINANCE_FUTURES": _sidecar_row(
                    asset_uid=future_uid,
                    asset_unique_identifier="BTC/USDT__BINANCE_FUTURES",
                )
            }
            results = register_binance_futures_assets(
                plan,
                registration_resolution=resolution,
            )

        asset_api.upsert_many.assert_called_once_with(
            [{"unique_identifier": "USDT__BINANCE", "asset_type": "currency"}]
        )
        index_type_api.upsert.assert_called_once_with(
            index_type="crypto",
            display_name="Crypto",
            description="Crypto venue reference indexes used as derivative underlyings.",
        )
        index_api.upsert_many.assert_called_once_with(
            [
                {
                    "unique_identifier": "BTC/USDT__BINANCE_INDEX",
                    "index_type": "crypto",
                    "display_name": "Binance BTC/USDT Index",
                    "calculation_method": "custom",
                    "value_format": "decimal",
                    "metadata_json": {
                        "pair": "BTCUSDT",
                        "base_asset_symbol": "BTC",
                        "quote_asset_symbol": "USDT",
                    },
                }
            ]
        )
        future_api.upsert_many.assert_called_once()
        (future_payload,) = future_api.upsert_many.call_args.args[0]
        self.assertEqual(future_payload["unique_identifier"], "BTC/USDT__BINANCE_FUTURES")
        self.assertEqual(future_payload["underlying_index_uid"], index_uid)
        self.assertEqual(results["futures"], {"BTC/USDT__BINANCE_FUTURES": future})
        self.assertEqual(future.current_snapshot.name, "BTCUSDT")
        self.assertEqual(future.current_snapshot.ticker, "BTCUSDT")
        sidecar_mock.assert_called_once()
        # ms-markets interpolates no prices of an Asset without a trading calendar.
        link_mock.assert_called_once_with(["BTC/USDT__BINANCE_FUTURES"])
        self.assertEqual(snapshots_mock.call_count, 2)
        currency_snapshot_call = snapshots_mock.call_args_list[0]
        future_snapshot_call = snapshots_mock.call_args_list[1]
        self.assertEqual(currency_snapshot_call.kwargs["time_index"], plan.generated_at)
        self.assertEqual(future_snapshot_call.kwargs["time_index"], plan.generated_at)
        self.assertEqual(
            [
                {
                    "asset_identifier": definition.unique_identifier,
                    **definition.snapshot,
                }
                for definition in currency_snapshot_call.args[0]
            ],
            [{"asset_identifier": "USDT__BINANCE"}],
        )
        self.assertEqual(
            [
                {
                    "asset_identifier": definition.unique_identifier,
                    **definition.snapshot,
                }
                for definition in future_snapshot_call.args[0]
            ],
            [
                {
                    "asset_identifier": "BTC/USDT__BINANCE_FUTURES",
                    "symbol": "BTCUSDT",
                    "asset_ticker_group_id": "BTC",
                },
            ],
        )

    def test_write_binance_futures_asset_characteristics_persists_binance_fields(self) -> None:
        contract = _contract()
        future_uid = uuid.uuid4()
        plan = SimpleNamespace(
            generated_at=dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc),
            futures_type=BINANCE_FUTURES_TYPE,
            perpetuals=[contract],
            delivery_futures=[],
        )
        written_values: list[dict[str, object]] = []

        def fake_upsert(*, context: object, values: dict[str, object]) -> SimpleNamespace:
            del context
            written_values.append(values)
            return SimpleNamespace(asset_unique_identifier=values["asset_unique_identifier"])

        with (
            patch(
                "src.assets.binance_asset_characteristics.ensure_binance_asset_characteristics_context",
                return_value=object(),
            ),
            patch(
                "src.assets.binance_asset_characteristics._upsert_characteristics_row",
                side_effect=fake_upsert,
            ),
        ):
            result = write_binance_futures_asset_characteristics(
                plan=plan,
                futures_by_unique_identifier={
                    contract.unique_identifier: SimpleNamespace(uid=future_uid)
                },
            )

        self.assertEqual(list(result), ["BTC/USDT__BINANCE_FUTURES"])
        self.assertEqual(written_values[0]["asset_uid"], future_uid)
        self.assertEqual(written_values[0]["asset_family"], "usdm_futures")
        self.assertEqual(written_values[0]["asset_kind"], "usdm_future")
        self.assertEqual(written_values[0]["binance_symbol"], "BTCUSDT")
        self.assertEqual(written_values[0]["margin_asset_unique_identifier"], "USDT__BINANCE")
        self.assertEqual(
            written_values[0]["underlying_index_unique_identifier"],
            "BTC/USDT__BINANCE_INDEX",
        )


if __name__ == "__main__":
    unittest.main()
