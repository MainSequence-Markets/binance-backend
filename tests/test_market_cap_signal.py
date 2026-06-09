from __future__ import annotations

import datetime as dt
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd

from mainsequence.client.metatables import UpdateStatistics
from msm_portfolios.configuration import MarketsTimeSeries
from msm_portfolios.contrib.signals.market_cap import MarketCapConfig

from src.portfolios.market_cap_signal import (
    BinanceMarketCapSignal,
    signal_asset_start_date,
)


class BinanceMarketCapSignalTests(unittest.TestCase):
    def test_signal_asset_start_date_reads_nested_signal_weight_stats(self) -> None:
        last_update = dt.datetime(2024, 1, 2, tzinfo=dt.timezone.utc)
        fallback = dt.datetime(2017, 1, 1, tzinfo=dt.timezone.utc)
        stats = UpdateStatistics(
            index_progress={"signal-uid": {"XLM/USDT__BINANCE": last_update}},
        )

        self.assertEqual(
            signal_asset_start_date(
                stats,
                signal_uid="signal-uid",
                asset_identifier="XLM/USDT__BINANCE",
                fallback_date=fallback,
            ),
            last_update,
        )

    def test_signal_asset_start_date_uses_fallback_for_new_signal_uid(self) -> None:
        fallback = dt.datetime(2017, 1, 1, tzinfo=dt.timezone.utc)
        stats = UpdateStatistics(
            index_progress={"other-signal": {"XLM/USDT__BINANCE": dt.datetime(2024, 1, 2)}},
        )

        self.assertEqual(
            signal_asset_start_date(
                stats,
                signal_uid="signal-uid",
                asset_identifier="XLM/USDT__BINANCE",
                fallback_date=fallback,
            ),
            fallback,
        )

    def test_calculate_signal_weights_maps_base_market_cap_back_to_tradable_asset(
        self,
    ) -> None:
        asset = SimpleNamespace(
            unique_identifier="XLM/USDT__BINANCE",
            spot_reference_asset_unique_identifier="XLM__BINANCE",
        )
        signal = object.__new__(BinanceMarketCapSignal)
        signal.signal_configuration = MarketCapConfig(
            asset_list=[asset],
            market_cap_time_series=MarketsTimeSeries(unique_identifier="ignored"),
            volatility_control_configuration=None,
            minimum_atvr_ratio=0,
            rolling_atvr_volume_windows=[1],
            frequency_trading_percent=0,
            min_number_of_assets=1,
            num_top_assets=1,
        )
        update_statistics = UpdateStatistics(
            index_progress={"signal-uid": {"XLM/USDT__BINANCE": None}},
        )
        update_statistics._initial_fallback_date = dt.datetime(2017, 1, 1, tzinfo=dt.timezone.utc)
        signal.update_statistics = update_statistics
        signal._update_statistics_signal_uid = "signal-uid"

        time_index = pd.DatetimeIndex(
            ["2024-01-02T00:00:00Z"],
            name="time_index",
        )
        market_cap_index = pd.MultiIndex.from_arrays(
            [time_index, ["XLM__BINANCE"]],
            names=["time_index", "asset_identifier"],
        )
        historical_market_cap = pd.DataFrame(
            {"market_cap": [100.0], "price": [2.0], "volume": [50.0]},
            index=market_cap_index,
        )
        historical_market_cap_ts = MagicMock()
        historical_market_cap_ts.get_df_between_dates.return_value = historical_market_cap
        signal._historical_market_cap_ts = historical_market_cap_ts

        result = signal._calculate_signal_weights()

        historical_market_cap_ts.get_df_between_dates.assert_called_once()
        dimension_range_map = historical_market_cap_ts.get_df_between_dates.call_args.kwargs[
            "dimension_range_map"
        ]
        self.assertEqual(
            dimension_range_map[0]["coordinate"],
            {"asset_identifier": "XLM__BINANCE"},
        )
        self.assertIn((time_index[0], "XLM/USDT__BINANCE"), result.index)


if __name__ == "__main__":
    unittest.main()
