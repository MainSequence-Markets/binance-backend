"""Interpolated prices are stored by Binance instrument and read by the Assets a portfolio holds."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from msm_portfolios.contrib.prices.updaters import InterpolatedPrices

from src.portfolios.prices import BinanceHeldAssetPrices, BinanceHeldAssetPricesConfig

BTC, ETH, USDT = "BTC__BINANCE", "ETH__BINANCE", "USDT__BINANCE"
BTC_USDT, ETH_USDT = "BTC/USDT__BINANCE", "ETH/USDT__BINANCE"
DAY_1, DAY_2 = pd.Timestamp("2026-01-01T00:00:00Z"), pd.Timestamp("2026-01-02T00:00:00Z")


@pytest.fixture
def stored_reads(monkeypatch) -> list[dict[str, Any]]:
    """The node's own table: BTC/USDT has two days of prices, and ETH/USDT only the first."""

    stored = pd.DataFrame(
        {"close": [100.0, 110.0, 20.0], "interpolated": [False, True, False]},
        index=pd.MultiIndex.from_tuples(
            [(DAY_1, BTC_USDT), (DAY_2, BTC_USDT), (DAY_1, ETH_USDT)],
            names=["time_index", "asset_identifier"],
        ),
    )
    reads: list[dict[str, Any]] = []

    def answer(kwargs: dict[str, Any]) -> pd.DataFrame:
        reads.append(kwargs)
        wanted = (kwargs.get("dimension_filters") or {}).get("asset_identifier")
        if wanted is None:
            return stored
        return stored[stored.index.get_level_values("asset_identifier").isin(wanted)]

    monkeypatch.setattr(
        InterpolatedPrices, "get_df_between_dates", lambda self, **kwargs: answer(kwargs)
    )
    monkeypatch.setattr(
        InterpolatedPrices,
        "get_last_observation",
        lambda self, **kwargs: answer(kwargs).groupby("asset_identifier").tail(1),
    )
    return reads


@pytest.fixture
def prices() -> BinanceHeldAssetPrices:
    node = object.__new__(BinanceHeldAssetPrices)
    node.interpolation_config = SimpleNamespace(
        price_asset_by_held_asset={BTC: BTC_USDT, ETH: ETH_USDT}, quote_asset_identifier=USDT
    )
    return node


def test_a_read_answers_for_the_held_assets(prices, stored_reads) -> None:
    frame = prices.get_df_between_dates(
        start_date=DAY_1, dimension_filters={"asset_identifier": [BTC]}
    )

    assert frame["close"].to_dict() == {(DAY_1, BTC): 100.0, (DAY_2, BTC): 110.0}
    # A price the interpolation carried forward stays marked as one.
    assert frame["interpolated"].tolist() == [False, True]
    assert stored_reads == [
        {"start_date": DAY_1, "dimension_filters": {"asset_identifier": [BTC_USDT]}}
    ]


def test_the_quote_asset_is_worth_one_whenever_an_instrument_has_a_price(
    prices, stored_reads
) -> None:
    quote = prices.get_df_between_dates(dimension_filters={"asset_identifier": [USDT]})
    assert quote["close"].to_dict() == {(DAY_1, USDT): 1.0, (DAY_2, USDT): 1.0}

    everything = prices.get_df_between_dates()
    assert set(everything.index.get_level_values("asset_identifier")) == {BTC, ETH, USDT}
    assert everything.loc[(DAY_1, ETH), "close"] == 20.0


def test_the_last_observation_is_one_row_per_held_asset(prices, stored_reads) -> None:
    ranges = [{"coordinate": {"asset_identifier": asset}} for asset in (BTC, ETH, USDT)]
    last = prices.get_last_observation(dimension_range_map=ranges)

    assert last["close"].to_dict() == {
        (DAY_2, BTC): 110.0,
        (DAY_1, ETH): 20.0,
        (DAY_2, USDT): 1.0,
    }
    (read,) = stored_reads
    assert [entry["coordinate"] for entry in read["dimension_range_map"]] == [
        {"asset_identifier": BTC_USDT},
        {"asset_identifier": ETH_USDT},
    ]


def test_the_node_reads_its_own_progress_by_instrument(prices, stored_reads) -> None:
    ranges = [{"coordinate": {"asset_identifier": BTC_USDT}}]
    frame = prices.get_df_between_dates(dimension_range_map=ranges)

    assert set(frame.index.get_level_values("asset_identifier")) == {BTC_USDT, ETH_USDT}
    assert stored_reads == [{"dimension_range_map": ranges}]


def test_an_asset_without_an_instrument_is_refused(prices, stored_reads) -> None:
    with pytest.raises(ValueError, match="No Binance instrument values: SOL__BINANCE"):
        prices.get_df_between_dates(dimension_filters={"asset_identifier": [BTC, "SOL__BINANCE"]})
    assert stored_reads == []


@pytest.mark.parametrize(
    ("instruments", "message"),
    [
        ({BTC: BTC_USDT, ETH: BTC_USDT}, "cannot value two held Assets"),
        ({BTC: BTC_USDT, USDT: "USDT/USDC__BINANCE"}, "takes no instrument"),
    ],
)
def test_one_instrument_values_one_held_asset(instruments, message) -> None:
    configuration = BinanceHeldAssetPricesConfig.model_construct(
        price_asset_by_held_asset=instruments, quote_asset_identifier=USDT
    )
    with pytest.raises(ValueError, match=message):
        configuration._one_instrument_per_held_asset()
