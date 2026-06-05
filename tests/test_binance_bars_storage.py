from __future__ import annotations

import unittest

from src.data_nodes.binance_bars_storage import (
    SUPPORTED_BAR_FREQUENCIES,
    BinanceTradeImbalanceBarsStorage,
    binance_bars_storage_models,
    is_supported_bar_frequency,
    kline_bars_storage,
    kline_bars_storage_models,
    trade_time_bars_storage,
    trade_time_bars_storage_models,
)

# The exact table contracts the migration must preserve (migration plan B1).
# Index for all three: (time_index, unique_identifier); open_time is int64 epoch-ns.
_INDEX = ["time_index", "unique_identifier"]
_KLINE_COLUMNS = [
    "time_index",
    "unique_identifier",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "quote_asset_volume",
    "number_of_trades",
    "taker_buy_base_asset_volume",
    "taker_buy_quote_asset_volume",
    "open_time",
]
_TRADE_TIME_COLUMNS = [
    "time_index",
    "unique_identifier",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "vwap",
    "open_time",
]
_IMBALANCE_COLUMNS = [
    "time_index",
    "unique_identifier",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "vwap",
    "open_time",
    "imbalance_at_close",
]


def _column_names(storage_table) -> list[str]:
    return [column.name for column in storage_table.__table__.columns]


def _unique_identifier_fk_target(storage_table) -> str | None:
    foreign_keys = list(storage_table.__table__.c.unique_identifier.foreign_keys)
    return foreign_keys[0].target_fullname if foreign_keys else None


class BinanceBarsStorageContractTests(unittest.TestCase):
    def test_kline_storage_preserves_identifier_columns_and_index(self) -> None:
        storage = kline_bars_storage("1d")
        self.assertEqual(storage.__metatable_identifier__, "binance_1d_kline_bars")
        self.assertEqual(_column_names(storage), _KLINE_COLUMNS)
        self.assertEqual(list(storage.__index_names__), _INDEX)
        self.assertEqual(storage.__time_index_name__, "time_index")

    def test_trade_time_storage_preserves_identifier_columns_and_index(self) -> None:
        storage = trade_time_bars_storage("1d")
        self.assertEqual(storage.__metatable_identifier__, "binance_1d_trade_bars")
        self.assertEqual(_column_names(storage), _TRADE_TIME_COLUMNS)
        self.assertEqual(list(storage.__index_names__), _INDEX)

    def test_imbalance_storage_preserves_fixed_identifier_columns_and_index(self) -> None:
        self.assertEqual(
            BinanceTradeImbalanceBarsStorage.__metatable_identifier__,
            "binance_trade_imbalance_bars",
        )
        self.assertEqual(_column_names(BinanceTradeImbalanceBarsStorage), _IMBALANCE_COLUMNS)
        self.assertEqual(list(BinanceTradeImbalanceBarsStorage.__index_names__), _INDEX)

    def test_frequency_normalised_into_identifier(self) -> None:
        self.assertEqual(
            kline_bars_storage("1day").__metatable_identifier__,
            "binance_1d_kline_bars",
        )

    def test_factory_is_memoised_per_frequency(self) -> None:
        self.assertIs(kline_bars_storage("1d"), kline_bars_storage("1d"))
        self.assertIs(trade_time_bars_storage("1h"), trade_time_bars_storage("1h"))

    def test_storage_tables_declare_asset_foreign_key(self) -> None:
        # The unique_identifier column must FK to AssetTable.unique_identifier
        # (ms-markets asset-indexed storage contract).
        for storage in (
            kline_bars_storage("1d"),
            trade_time_bars_storage("1d"),
            BinanceTradeImbalanceBarsStorage,
        ):
            target = _unique_identifier_fk_target(storage)
            self.assertIsNotNone(target, f"{storage.__name__} is missing the asset FK")
            self.assertTrue(
                target.endswith(".unique_identifier"),
                f"{storage.__name__} FK should target AssetTable.unique_identifier, got {target!r}",
            )

    def test_each_frequency_maps_to_a_distinct_physical_table(self) -> None:
        from mainsequence.meta_tables import (
            time_indexed_registration_request_from_sqlalchemy_model as _req,
        )

        one_day = kline_bars_storage("1d")
        one_hour = kline_bars_storage("1h")
        self.assertIsNot(one_day, one_hour)
        self.assertNotEqual(
            one_day.__metatable_identifier__,
            one_hour.__metatable_identifier__,
        )
        # Frequency is carried by __cadence__ (an interval token), not an extra-hash tag.
        self.assertEqual(one_day.__cadence__, "1d")
        self.assertEqual(one_hour.__cadence__, "1h")
        self.assertNotEqual(one_day.__table__.fullname, one_hour.__table__.fullname)
        # Same column shape -> distinct __cadence__ must yield distinct SDK storage hashes.
        day_hash = _req(one_day, data_source_uid="test").storage_hash
        hour_hash = _req(one_hour, data_source_uid="test").storage_hash
        self.assertNotEqual(day_hash, hour_hash)

    def test_cadence_is_set_to_the_bar_interval_for_every_frequency(self) -> None:
        for freq in SUPPORTED_BAR_FREQUENCIES:
            self.assertEqual(kline_bars_storage(freq).__cadence__, freq)
            self.assertEqual(trade_time_bars_storage(freq).__cadence__, freq)
        # Information-driven imbalance bars are not time-cadenced.
        self.assertIsNone(getattr(BinanceTradeImbalanceBarsStorage, "__cadence__", None))


class UpdateStatisticsWatermarkContractTests(unittest.TestCase):
    """Lock the UpdateStatistics watermark API that BaseBinanceBarsNode.update() depends on.

    The bars previously called ``update_statistics.get_last_update_index_2d(...)``, which does not
    exist on the ms-markets ``UpdateStatistics`` class; the supported method is
    ``get_last_update_for_identity(...)`` and it returns ``None`` for a never-updated asset (the
    first-run fallback path in ``_last_update_for_asset``). This test fails loudly if either changes.
    """

    def test_update_statistics_exposes_get_last_update_for_identity(self) -> None:
        from mainsequence.client import UpdateStatistics

        stats = UpdateStatistics.return_empty()
        self.assertTrue(hasattr(stats, "get_last_update_for_identity"))
        self.assertFalse(
            hasattr(stats, "get_last_update_index_2d"),
            "get_last_update_index_2d reappeared; revisit _last_update_for_asset.",
        )

    def test_get_last_update_for_identity_returns_none_for_unknown_asset(self) -> None:
        from mainsequence.client import UpdateStatistics

        stats = UpdateStatistics.return_empty()
        # None is the signal that _last_update_for_asset() must coerce to get_offset_start().
        self.assertIsNone(stats.get_last_update_for_identity("BTC/USDT__BINANCE"))


class SupportedFrequencyModelSetTests(unittest.TestCase):
    """ADR 0006 (Option 1): a fixed, enumerable per-frequency model set for the migration provider."""

    def test_is_supported_normalizes_aliases_and_rejects_unknown(self) -> None:
        self.assertTrue(is_supported_bar_frequency("1d"))
        self.assertTrue(is_supported_bar_frequency("1day"))  # alias -> 1d
        self.assertFalse(is_supported_bar_frequency("3s"))
        self.assertFalse(is_supported_bar_frequency("nonsense"))

    def test_enumerators_cover_every_supported_frequency(self) -> None:
        self.assertEqual(len(kline_bars_storage_models()), len(SUPPORTED_BAR_FREQUENCIES))
        self.assertEqual(len(trade_time_bars_storage_models()), len(SUPPORTED_BAR_FREQUENCIES))

    def test_full_model_set_is_fixed_and_enumerable(self) -> None:
        models = binance_bars_storage_models()
        # 1 kline + 1 trade-time per frequency, plus the single fixed imbalance table.
        self.assertEqual(len(models), 2 * len(SUPPORTED_BAR_FREQUENCIES) + 1)
        self.assertIn(BinanceTradeImbalanceBarsStorage, models)
        identifiers = {m.__metatable_identifier__ for m in models}
        self.assertIn("binance_1d_kline_bars", identifiers)
        self.assertIn("binance_1d_trade_bars", identifiers)
        self.assertIn("binance_trade_imbalance_bars", identifiers)
        # No duplicate identifiers (the migration registry rejects duplicates).
        self.assertEqual(len(identifiers), len(models))

    def test_model_set_classes_are_memoised_singletons(self) -> None:
        first = binance_bars_storage_models()
        second = binance_bars_storage_models()
        # same class objects across calls (SQLAlchemy maps each class once).
        self.assertEqual([id(m) for m in first], [id(m) for m in second])


if __name__ == "__main__":
    unittest.main()
