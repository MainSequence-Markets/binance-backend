from __future__ import annotations

import datetime as dt
import unittest
import uuid
from unittest.mock import ANY, patch

from src.assets.binance_asset_characteristics import (
    BinanceAssetCharacteristics,
    BinanceAssetCharacteristicsTable,
    BinanceSpotAssetCharacteristicsLookup,
    load_binance_spot_asset_characteristics_lookup,
    resolve_binance_spot_asset_characteristics_by_identity,
)


class BinanceAssetCharacteristicsLookupTests(unittest.TestCase):
    def test_table_uses_project_markets_base_identifier(self) -> None:
        self.assertEqual(
            BinanceAssetCharacteristicsTable.__markets_base_identifier__,
            "BinanceAssetCharacteristics",
        )
        self.assertTrue(
            BinanceAssetCharacteristicsTable.__metatable_identifier__.endswith(
                ".BinanceAssetCharacteristics"
            )
        )

    @staticmethod
    def _row(
        *,
        asset_uid: uuid.UUID,
        unique_identifier: str,
        binance_symbol: str,
    ) -> dict[str, object]:
        observed_at = dt.datetime(2026, 5, 27, tzinfo=dt.timezone.utc)
        return {
            "uid": asset_uid,
            "asset_uid": asset_uid,
            "asset_unique_identifier": unique_identifier,
            "asset_family": "spot",
            "venue": "binance",
            "market_type": "spot",
            "asset_kind": "spot",
            "binance_symbol": binance_symbol,
            "display_symbol": unique_identifier.removesuffix("__BINANCE"),
            "status": "TRADING",
            "base_asset_unique_identifier": "BTC__BINANCE",
            "quote_asset_unique_identifier": "USDT__BINANCE",
            "is_spot_trading_allowed": True,
            "is_margin_trading_allowed": False,
            "source_retrieved_at": observed_at,
            "last_seen_at": observed_at,
        }

    def test_load_lookup_indexes_rows_by_uid_and_unique_identifier(self) -> None:
        asset_uid = uuid.uuid4()
        search_calls: list[dict[str, object]] = []

        def fake_search_model(
            context: object,
            *,
            model: object,
            filters: dict[str, object],
            in_filters: dict[str, list[object]],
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
                    self._row(
                        asset_uid=asset_uid,
                        unique_identifier="BTC/USDT__BINANCE",
                        binance_symbol="BTCUSDT",
                    )
                ]
            }

        context = object()
        with (
            patch(
                "src.assets.binance_asset_characteristics.ensure_binance_asset_characteristics_context",
                return_value=context,
            ),
            patch(
                "src.assets.binance_asset_characteristics._load_msm_query_helpers",
                return_value=(lambda result: result["rows"], fake_search_model),
            ),
        ):
            lookup = load_binance_spot_asset_characteristics_lookup(
                asset_uids=[asset_uid],
                asset_unique_identifiers=["BTC/USDT__BINANCE"],
            )

        self.assertEqual(
            lookup.by_asset_uid[asset_uid].asset_unique_identifier,
            "BTC/USDT__BINANCE",
        )
        self.assertEqual(
            lookup.by_asset_unique_identifier["BTC/USDT__BINANCE"].asset_uid,
            asset_uid,
        )
        self.assertEqual(
            search_calls,
            [
                {
                    "context": context,
                    "model": ANY,
                    "filters": {"asset_family": "spot", "asset_kind": "spot"},
                    "in_filters": {"asset_uid": [asset_uid]},
                    "limit": 500,
                },
                {
                    "context": context,
                    "model": ANY,
                    "filters": {"asset_family": "spot", "asset_kind": "spot"},
                    "in_filters": {"asset_unique_identifier": ["BTC/USDT__BINANCE"]},
                    "limit": 500,
                },
            ],
        )

    def test_resolve_by_identity_raises_for_missing_rows(self) -> None:
        with self.assertRaisesRegex(ValueError, "Missing BinanceAssetCharacteristics row"):
            resolve_binance_spot_asset_characteristics_by_identity(
                asset_uid=uuid.uuid4(),
                asset_unique_identifier="BTC/USDT__BINANCE",
                lookup=BinanceSpotAssetCharacteristicsLookup(),
            )

    def test_resolve_by_identity_rejects_malformed_rows(self) -> None:
        asset_uid = uuid.uuid4()
        malformed_row = BinanceAssetCharacteristics.model_validate(
            self._row(
                asset_uid=asset_uid,
                unique_identifier="ETH/USDT__BINANCE",
                binance_symbol="ETHUSDT",
            )
        )
        lookup = BinanceSpotAssetCharacteristicsLookup(
            by_asset_uid={asset_uid: malformed_row}
        )

        with self.assertRaisesRegex(
            ValueError,
            "does not match requested asset_unique_identifier",
        ):
            resolve_binance_spot_asset_characteristics_by_identity(
                asset_uid=asset_uid,
                asset_unique_identifier="BTC/USDT__BINANCE",
                lookup=lookup,
            )

    def test_load_lookup_rejects_conflicting_unique_identifier_rows(self) -> None:
        first_uid = uuid.uuid4()
        second_uid = uuid.uuid4()

        def fake_search_model(
            context: object,
            *,
            model: object,
            filters: dict[str, object],
            in_filters: dict[str, list[object]],
            limit: int,
        ) -> dict[str, object]:
            del context, model, filters, limit
            self.assertEqual(
                in_filters,
                {"asset_unique_identifier": ["BTC/USDT__BINANCE"]},
            )
            return {
                "rows": [
                    self._row(
                        asset_uid=first_uid,
                        unique_identifier="BTC/USDT__BINANCE",
                        binance_symbol="BTCUSDT",
                    ),
                    self._row(
                        asset_uid=second_uid,
                        unique_identifier="BTC/USDT__BINANCE",
                        binance_symbol="BTCUSDT",
                    ),
                ]
            }

        with (
            patch(
                "src.assets.binance_asset_characteristics.ensure_binance_asset_characteristics_context",
                return_value=object(),
            ),
            patch(
                "src.assets.binance_asset_characteristics._load_msm_query_helpers",
                return_value=(lambda result: result["rows"], fake_search_model),
            ),
        ):
            with self.assertRaisesRegex(
                LookupError,
                "asset_unique_identifier values",
            ):
                load_binance_spot_asset_characteristics_lookup(
                    asset_unique_identifiers=["BTC/USDT__BINANCE"],
                )

    def test_load_lookup_rejects_conflicting_asset_uid_rows(self) -> None:
        asset_uid = uuid.uuid4()

        def fake_search_model(
            context: object,
            *,
            model: object,
            filters: dict[str, object],
            in_filters: dict[str, list[object]],
            limit: int,
        ) -> dict[str, object]:
            del context, model, filters, limit
            self.assertEqual(in_filters, {"asset_uid": [asset_uid]})
            return {
                "rows": [
                    self._row(
                        asset_uid=asset_uid,
                        unique_identifier="BTC/USDT__BINANCE",
                        binance_symbol="BTCUSDT",
                    ),
                    self._row(
                        asset_uid=asset_uid,
                        unique_identifier="ETH/USDT__BINANCE",
                        binance_symbol="ETHUSDT",
                    ),
                ]
            }

        with (
            patch(
                "src.assets.binance_asset_characteristics.ensure_binance_asset_characteristics_context",
                return_value=object(),
            ),
            patch(
                "src.assets.binance_asset_characteristics._load_msm_query_helpers",
                return_value=(lambda result: result["rows"], fake_search_model),
            ),
        ):
            with self.assertRaisesRegex(
                LookupError,
                "asset_uid values",
            ):
                load_binance_spot_asset_characteristics_lookup(asset_uids=[asset_uid])


if __name__ == "__main__":
    unittest.main()
