"""ms-markets' ``MarketCap`` signal on this connector's Assets.

It ranks the reference currency's market cap and writes the weight of the Asset that is held.
"""

from __future__ import annotations

import datetime as dt
from unittest.mock import MagicMock

import pandas as pd
import pytest
from msm_portfolios.configuration import MarketsTimeSeries
from msm_portfolios.contrib.signals.market_cap import MarketCap, MarketCapConfig

from metatables import UpdateStatistics
from src.portfolios.builder import MarketCapSignalAsset


@pytest.mark.parametrize("held", ["XLM__BINANCE", "XLM/USDT__BINANCE_FUTURES"])
def test_the_reference_market_cap_gives_the_held_asset_its_weight(held) -> None:
    signal = object.__new__(MarketCap)
    signal.signal_configuration = MarketCapConfig(
        asset_list=[
            MarketCapSignalAsset(
                asset_identifier=held, spot_reference_asset_unique_identifier="XLM__BINANCE"
            )
        ],
        market_cap_time_series=MarketsTimeSeries(unique_identifier="ignored"),
        volatility_control_configuration=None,
        minimum_atvr_ratio=0,
        rolling_atvr_volume_windows=[1],
        frequency_trading_percent=0,
        min_number_of_assets=1,
        num_top_assets=1,
    )
    signal.update_statistics = UpdateStatistics(index_progress={"signal-uid": {held: None}})
    signal.update_statistics._initial_fallback_date = dt.datetime(2017, 1, 1, tzinfo=dt.UTC)
    signal._update_statistics_signal_uid = "signal-uid"
    when = pd.Timestamp("2024-01-02T00:00:00Z")
    market_cap = MagicMock()
    market_cap.get_df_between_dates.return_value = pd.DataFrame(
        {"market_cap": [100.0], "price": [2.0], "volume": [50.0]},
        index=pd.MultiIndex.from_tuples(
            [(when, "XLM__BINANCE")], names=["time_index", "asset_identifier"]
        ),
    )
    signal._historical_market_cap_ts = market_cap

    result = signal._calculate_signal_weights()

    (read,) = market_cap.get_df_between_dates.call_args_list
    assert [entry["coordinate"] for entry in read.kwargs["dimension_range_map"]] == [
        {"asset_identifier": "XLM__BINANCE"}
    ]
    assert result["signal_weight"].to_dict() == {(when, held): 1.0}
