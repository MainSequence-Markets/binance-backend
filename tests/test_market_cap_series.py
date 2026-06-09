from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
from mainsequence.client.metatables import UpdateStatistics

from src.portfolios import market_cap_series
from src.portfolios.market_cap_series import (
    BinanceMarketCap,
    binance_market_cap_asset_identifier,
)


class BinanceMarketCapTests(unittest.TestCase):
    def test_market_cap_asset_identifier_uses_spot_currency_asset(self) -> None:
        self.assertEqual(
            binance_market_cap_asset_identifier("BTC/USDT__BINANCE"),
            "BTC__BINANCE",
        )
        self.assertEqual(
            binance_market_cap_asset_identifier("BTC/USDT__BINANCE_FUTURES"),
            "BTC__BINANCE",
        )
        self.assertEqual(
            binance_market_cap_asset_identifier("BTC__BINANCE"),
            "BTC__BINANCE",
        )

    def test_resolve_bars_source_accepts_source_price_instance_dependency(self) -> None:
        source_price = MagicMock()

        bars_ts, bars_table_uid = BinanceMarketCap._resolve_bars_source(
            bars_table_uid=None,
            source_price_instance=source_price,
        )

        self.assertIs(bars_ts, source_price)
        self.assertIsNone(bars_table_uid)

        node = object.__new__(BinanceMarketCap)
        node.bars_ts = bars_ts
        self.assertIs(node.dependencies()["bars_ts"], source_price)

    def test_resolve_bars_source_keeps_bars_table_uid_compatibility(self) -> None:
        api_node = MagicMock()

        with patch(
            "src.portfolios.market_cap_series.APIDataNode.build_from_table_uid",
            return_value=api_node,
        ) as build_from_table_uid:
            bars_ts, bars_table_uid = BinanceMarketCap._resolve_bars_source(
                bars_table_uid="bars-table-uid",
                source_price_instance=None,
            )

        build_from_table_uid.assert_called_once_with("bars-table-uid")
        self.assertIs(bars_ts, api_node)
        self.assertEqual(bars_table_uid, "bars-table-uid")

        node = object.__new__(BinanceMarketCap)
        node.bars_ts = bars_ts
        self.assertIs(node.dependencies()["bars_ts"], api_node)

    def test_resolve_bars_source_requires_exactly_one_price_source(self) -> None:
        with self.assertRaisesRegex(ValueError, "exactly one price source"):
            BinanceMarketCap._resolve_bars_source(
                bars_table_uid=None,
                source_price_instance=None,
            )

        with self.assertRaisesRegex(ValueError, "exactly one price source"):
            BinanceMarketCap._resolve_bars_source(
                bars_table_uid="bars-table-uid",
                source_price_instance=MagicMock(),
            )

    def test_init_configures_published_asset_list_as_market_cap_assets(self) -> None:
        asset_identifiers = BinanceMarketCap._derive_market_cap_asset_identifiers(
            source_asset_identifiers=[
                SimpleNamespace(
                    asset_identifier="BTC/USDT__BINANCE",
                    spot_reference_asset_unique_identifier="BTC__BINANCE",
                ),
                SimpleNamespace(
                    asset_identifier="BTC/USDT__BINANCE_FUTURES",
                    spot_reference_asset_unique_identifier="BTC__BINANCE",
                ),
            ]
        )

        self.assertEqual(asset_identifiers, ["BTC__BINANCE"])

    def test_update_normalizes_time_index_to_utc_ns(self) -> None:
        time_index = pd.DatetimeIndex(
            ["2026-01-01T00:00:00Z"],
            dtype="datetime64[us, UTC]",
            name="time_index",
        )
        index = pd.MultiIndex.from_arrays(
            [time_index, ["BTC/USDT__BINANCE"]],
            names=["time_index", "asset_identifier"],
        )
        bars = pd.DataFrame(
            {
                "close": [100.0],
                "volume": [12.0],
            },
            index=index,
        )
        api_node = MagicMock()
        api_node.get_df_between_dates.return_value = bars

        node = object.__new__(BinanceMarketCap)
        node.bars_ts = api_node
        node._supply_map = {"BTC__BINANCE": 10.0}
        node._source_asset_items = [
            SimpleNamespace(
                asset_identifier="BTC/USDT__BINANCE",
                spot_reference_asset_unique_identifier="BTC__BINANCE",
            )
        ]
        node._source_asset_identifiers = ["BTC/USDT__BINANCE"]
        node.update_statistics = UpdateStatistics(index_progress={})
        result = node.update()

        api_node.get_df_between_dates.assert_called_once_with(
            dimension_range_map=[
                {
                    "coordinate": {"asset_identifier": "BTC/USDT__BINANCE"},
                    "start_date": market_cap_series._OFFSET_START,
                    "start_date_operand": ">=",
                }
            ],
        )
        self.assertEqual(
            str(result.index.get_level_values("time_index").dtype),
            "datetime64[ns, UTC]",
        )
        self.assertEqual(
            result.loc[(time_index[0], "BTC__BINANCE"), "market_cap"],
            1000.0,
        )
        self.assertNotIn(
            "BTC/USDT__BINANCE",
            set(result.index.get_level_values("asset_identifier")),
        )

    def test_update_reads_only_source_bars_after_market_cap_asset_last_update(
        self,
    ) -> None:
        last_update = pd.Timestamp("2024-01-01T00:00:00Z").to_pydatetime()
        next_time = pd.DatetimeIndex(
            ["2024-01-02T00:00:00Z"],
            dtype="datetime64[ns, UTC]",
            name="time_index",
        )
        index = pd.MultiIndex.from_arrays(
            [next_time, ["BTC/USDT__BINANCE"]],
            names=["time_index", "asset_identifier"],
        )
        bars = pd.DataFrame(
            {
                "close": [101.0],
                "volume": [13.0],
            },
            index=index,
        )
        api_node = MagicMock()
        api_node.get_df_between_dates.return_value = bars

        node = object.__new__(BinanceMarketCap)
        node.bars_ts = api_node
        node._supply_map = {"BTC__BINANCE": 10.0}
        node._source_asset_items = [
            SimpleNamespace(
                asset_identifier="BTC/USDT__BINANCE",
                spot_reference_asset_unique_identifier="BTC__BINANCE",
            )
        ]
        node._source_asset_identifiers = ["BTC/USDT__BINANCE"]
        node.update_statistics = UpdateStatistics(
            index_progress={"BTC__BINANCE": last_update}
        )

        result = node.update()

        api_node.get_df_between_dates.assert_called_once_with(
            dimension_range_map=[
                {
                    "coordinate": {"asset_identifier": "BTC/USDT__BINANCE"},
                    "start_date": last_update,
                    "start_date_operand": ">",
                }
            ],
        )
        self.assertEqual(
            result.loc[(next_time[0], "BTC__BINANCE"), "market_cap"],
            1010.0,
        )


if __name__ == "__main__":
    unittest.main()
