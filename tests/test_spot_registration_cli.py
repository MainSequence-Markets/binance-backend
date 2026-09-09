from __future__ import annotations

import json
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from src.registration.single_asset import (
    OPTION_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS,
    SingleAssetRegistrationRequest,
    run_single_asset_registration,
)
from src.registration.single_asset import (
    SPOT_ASSET_CLASS as SINGLE_SPOT_ASSET_CLASS,
)
from src.registration.top_market_cap import (
    SPOT_ASSET_CLASS as TOP_SPOT_ASSET_CLASS,
)
from src.registration.top_market_cap import (
    TopMarketCapRegistrationRequest,
    run_top_market_cap_registration,
)


def _asset(
    unique_identifier: str,
    asset_type: str,
    *,
    uid: uuid.UUID | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        unique_identifier=unique_identifier,
        asset_type=asset_type,
        uid=uid or uuid.uuid4(),
    )


class SpotRegistrationCliTests(unittest.TestCase):
    def test_run_single_asset_registration_emits_uid_based_spot_results(self) -> None:
        plan = SimpleNamespace(
            summary=lambda: {"currency_assets": 2, "spot_pairs": 1},
            currencies=[
                SimpleNamespace(unique_identifier="BTC__BINANCE"),
                SimpleNamespace(unique_identifier="USDT__BINANCE"),
            ],
            spot_pairs=[
                SimpleNamespace(unique_identifier="BTC/USDT__BINANCE"),
            ],
        )
        resolution = SimpleNamespace(
            has_conflicts=False,
            existing_currency_uids_by_unique_identifier={"BTC__BINANCE": uuid.uuid4()},
            existing_spot_pair_uids_by_unique_identifier={},
            missing_currencies=[SimpleNamespace(unique_identifier="USDT__BINANCE")],
            missing_spot_pairs=[SimpleNamespace(unique_identifier="BTC/USDT__BINANCE")],
        )
        btc_asset = _asset("BTC__BINANCE", "currency")
        usdt_asset = _asset("USDT__BINANCE", "currency")
        pair_asset = _asset("BTC/USDT__BINANCE", "currency_spot")
        emitted_lines: list[str] = []

        with (
            patch(
                "src.assets.build_single_spot_pair_registration_plan",
                return_value=plan,
            ),
            patch(
                "src.assets.resolve_binance_spot_registration_plan",
                return_value=resolution,
            ),
            patch(
                "src.assets.register_binance_spot_assets",
                return_value={
                    "currencies": {
                        "BTC__BINANCE": btc_asset,
                        "USDT__BINANCE": usdt_asset,
                    },
                    "spot_pairs": {
                        "BTC/USDT__BINANCE": pair_asset,
                    },
                    "existing_currencies": {
                        "BTC__BINANCE": btc_asset,
                    },
                    "existing_spot_pairs": {},
                    "created_currencies": {
                        "USDT__BINANCE": usdt_asset,
                    },
                    "created_spot_pairs": {
                        "BTC/USDT__BINANCE": pair_asset,
                    },
                },
            ),
        ):
            run_single_asset_registration(
                SingleAssetRegistrationRequest(
                    asset_class=SINGLE_SPOT_ASSET_CLASS,
                    symbol="BTC/USDT",
                ),
                emit=emitted_lines.append,
            )

        planned_payload = json.loads(emitted_lines[1])
        result_payload = json.loads(emitted_lines[3])
        self.assertEqual(planned_payload["asset_class"], SINGLE_SPOT_ASSET_CLASS)
        self.assertEqual(
            planned_payload["existing_unique_identifiers"],
            ["BTC__BINANCE"],
        )
        self.assertEqual(
            result_payload["resolved_spot_pairs"],
            {"BTC/USDT__BINANCE": str(pair_asset.uid)},
        )
        self.assertEqual(
            result_payload["created_currencies"],
            {"USDT__BINANCE": str(usdt_asset.uid)},
        )
        self.assertEqual(
            result_payload["created_spot_pairs"],
            {"BTC/USDT__BINANCE": str(pair_asset.uid)},
        )

    def test_run_single_asset_registration_emits_uid_based_option_results(self) -> None:
        currency = _asset("BTC__BINANCE_OPTIONS", "currency")
        option = _asset("BTC/USDT_260327_100000_C__BINANCE_OPTIONS", "option")
        plan = SimpleNamespace(
            summary=lambda: {"currency_assets": 1, "options": 1},
            currencies=[SimpleNamespace(unique_identifier=currency.unique_identifier)],
            options=[SimpleNamespace(unique_identifier=option.unique_identifier)],
        )
        emitted_lines: list[str] = []

        with (
            patch(
                "src.assets.build_single_option_registration_plan",
                return_value=plan,
            ) as build_plan,
            patch(
                "src.assets.register_binance_options_assets",
                return_value={
                    "currencies": {currency.unique_identifier: currency},
                    "options": {option.unique_identifier: option},
                    "existing_currencies": {},
                    "existing_options": {},
                    "created_currencies": {currency.unique_identifier: currency},
                    "created_options": {option.unique_identifier: option},
                },
            ) as register_assets,
        ):
            run_single_asset_registration(
                SingleAssetRegistrationRequest(
                    asset_class=OPTION_ASSET_CLASS,
                    symbol="BTC-260327-100000-C",
                ),
                emit=emitted_lines.append,
            )

        build_plan.assert_called_once_with("BTC-260327-100000-C")
        register_assets.assert_called_once()
        result_payload = json.loads(emitted_lines[3])
        self.assertEqual(
            result_payload["resolved_options"],
            {option.unique_identifier: str(option.uid)},
        )
        self.assertEqual(
            result_payload["created_currencies"],
            {currency.unique_identifier: str(currency.uid)},
        )

    def test_run_single_asset_registration_emits_uid_based_futures_results(self) -> None:
        currency_uid = uuid.uuid4()
        index_uid = uuid.uuid4()
        future_uid = uuid.uuid4()
        future_definition = SimpleNamespace(
            unique_identifier="BTC/USDT__BINANCE_FUTURES",
        )
        index_definition = SimpleNamespace(
            unique_identifier="BTC/USDT__BINANCE_INDEX",
        )
        plan = SimpleNamespace(
            summary=lambda: {"currency_assets": 2, "usdm_perpetuals": 1},
            perpetuals=[future_definition],
            delivery_futures=[],
        )
        resolution = SimpleNamespace(
            has_conflicts=False,
            existing_currency_uids_by_unique_identifier={},
            missing_currency_unique_identifiers=["USDT__BINANCE"],
            existing_index_uids_by_unique_identifier={},
            missing_indexes=[index_definition],
            existing_future_uids_by_unique_identifier={},
            missing_futures=[future_definition],
        )
        currency = SimpleNamespace(
            unique_identifier="USDT__BINANCE",
            uid=currency_uid,
        )
        index = SimpleNamespace(
            unique_identifier="BTC/USDT__BINANCE_INDEX",
            uid=index_uid,
        )
        future = SimpleNamespace(
            unique_identifier="BTC/USDT__BINANCE_FUTURES",
            uid=future_uid,
        )
        emitted_lines: list[str] = []

        with (
            patch(
                "src.assets.build_single_usdm_perpetual_registration_plan",
                return_value=plan,
            ),
            patch(
                "src.assets.resolve_binance_futures_registration_plan",
                return_value=resolution,
            ),
            patch(
                "src.assets.register_binance_futures_assets",
                return_value={
                    "currency_references": {"USDT__BINANCE": currency},
                    "underlying_indexes": {"BTC/USDT__BINANCE_INDEX": index},
                    "futures": {"BTC/USDT__BINANCE_FUTURES": future},
                    "existing_currency_references": {},
                    "existing_underlying_indexes": {},
                    "existing_futures": {},
                    "created_currency_references": {"USDT__BINANCE": currency},
                    "created_underlying_indexes": {
                        "BTC/USDT__BINANCE_INDEX": index
                    },
                    "created_futures": {
                        "BTC/USDT__BINANCE_FUTURES": future
                    },
                },
            ),
        ):
            run_single_asset_registration(
                SingleAssetRegistrationRequest(
                    asset_class=USDM_FUTURE_ASSET_CLASS,
                    symbol="BTC/USDT",
                ),
                emit=emitted_lines.append,
            )

        planned_payload = json.loads(emitted_lines[1])
        result_payload = json.loads(emitted_lines[3])
        self.assertEqual(
            planned_payload["to_create_unique_identifiers"],
            [
                "BTC/USDT__BINANCE_FUTURES",
                "BTC/USDT__BINANCE_INDEX",
                "USDT__BINANCE",
            ],
        )
        self.assertEqual(
            result_payload["resolved_futures"],
            {"BTC/USDT__BINANCE_FUTURES": str(future_uid)},
        )
        self.assertEqual(
            result_payload["created_underlying_indexes"],
            {"BTC/USDT__BINANCE_INDEX": str(index_uid)},
        )

    def test_run_top_market_cap_registration_emits_category_uid_and_asset_uids_for_spot(self) -> None:
        pair_uid = uuid.uuid4()
        btc_uid = uuid.uuid4()
        category_uid = uuid.uuid4()
        selected_symbol = SimpleNamespace(
            base_asset="BTC",
            quote_asset="USDT",
            display_symbol="BTC/USDT",
        )
        spot_pair_definition = SimpleNamespace(
            unique_identifier="BTC/USDT__BINANCE",
            base_asset_symbol="BTC",
            base_asset_unique_identifier="BTC__BINANCE",
            quote_asset_unique_identifier="USDT__BINANCE",
            pricing_configuration=SimpleNamespace(
                model_dump=lambda **kwargs: {"binance_symbol": "BTCUSDT"}
            ),
        )
        plan = SimpleNamespace(
            summary=lambda: {"currency_assets": 2, "spot_pairs": 1},
            spot_pairs=[spot_pair_definition],
        )
        resolution = SimpleNamespace(
            has_conflicts=False,
            summary=lambda: {
                "existing_currency_assets": 1,
                "currency_assets_to_create": 1,
                "existing_spot_pairs": 0,
                "spot_pairs_to_create": 1,
                "conflicting_assets": 0,
            },
            existing_currency_uids_by_unique_identifier={"BTC__BINANCE": uuid.uuid4()},
            existing_spot_pair_uids_by_unique_identifier={},
            missing_currencies=[SimpleNamespace(unique_identifier="USDT__BINANCE")],
            missing_spot_pairs=[spot_pair_definition],
        )
        btc_asset = _asset("BTC__BINANCE", "currency", uid=btc_uid)
        usdt_asset = _asset("USDT__BINANCE", "currency")
        pair_asset = SimpleNamespace(
            unique_identifier="BTC/USDT__BINANCE",
            uid=pair_uid,
            asset_type="currency_spot",
        )
        category = SimpleNamespace(
            unique_identifier="BINANCE__TOP_1_MCAP",
            category_uid=str(category_uid),
            asset_uids=[str(btc_uid)],
        )
        emitted_lines: list[str] = []

        with (
            patch(
                "src.market_universe.resolve_top_market_cap_spot_universe",
                return_value=SimpleNamespace(
                    selection=SimpleNamespace(
                        selected_symbols=[selected_symbol],
                        missing_market_cap_symbols=[],
                    )
                ),
            ) as resolve_mock,
            patch(
                "src.assets.build_spot_registration_plan_for_symbols",
                return_value=plan,
            ),
            patch(
                "src.assets.resolve_binance_spot_registration_plan",
                return_value=resolution,
            ),
            patch(
                "src.assets.register_binance_spot_assets",
                return_value={
                    "currencies": {
                        "BTC__BINANCE": btc_asset,
                        "USDT__BINANCE": usdt_asset,
                    },
                    "spot_pairs": {
                        "BTC/USDT__BINANCE": pair_asset,
                    },
                    "existing_currencies": {"BTC__BINANCE": btc_asset},
                    "existing_spot_pairs": {},
                    "created_currencies": {"USDT__BINANCE": usdt_asset},
                    "created_spot_pairs": {"BTC/USDT__BINANCE": pair_asset},
                },
            ),
            patch(
                "src.market_universe.sync_top_market_cap_spot_asset_category",
                return_value=category,
            ),
        ):
            run_top_market_cap_registration(
                TopMarketCapRegistrationRequest(
                    asset_class=TOP_SPOT_ASSET_CLASS,
                    top_n=1,
                    quote_asset="USDT",
                ),
                emit=emitted_lines.append,
            )

        resolve_mock.assert_called_once_with(
            top_n=1,
            quote_asset="USDT",
            exclude_stablecoins=True,
            force_refresh_market_cap_state=False,
        )
        json_payloads = [json.loads(line) for line in emitted_lines if line.startswith("{")]
        planned_payload = json_payloads[1]
        result_payload = json_payloads[2]
        self.assertTrue(planned_payload["exclude_stablecoins"])
        self.assertEqual(
            planned_payload["spot_pairs_to_create"],
            [
                {
                    "unique_identifier": "BTC/USDT__BINANCE",
                    "base_asset_unique_identifier": "BTC__BINANCE",
                    "quote_asset_unique_identifier": "USDT__BINANCE",
                    "pricing_configuration": {"binance_symbol": "BTCUSDT"},
                }
            ],
        )
        self.assertEqual(
            result_payload["asset_category_uid"],
            str(category_uid),
        )
        self.assertEqual(
            result_payload["asset_category_asset_uids"],
            [str(btc_uid)],
        )
        self.assertEqual(
            result_payload["created_spot_pairs"],
            {"BTC/USDT__BINANCE": str(pair_uid)},
        )


if __name__ == "__main__":
    unittest.main()
