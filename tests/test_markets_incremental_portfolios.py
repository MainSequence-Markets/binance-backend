"""Exercise ms-markets #172 and #173 with two batches and the actual replay checks."""

import pandas as pd
import pytest
from ledger_backtest import CALENDAR_IDENTIFIER, calendar_events_ref, run_ledger
from msm_portfolios.accounting import MarketPriceValuationModel, PortfolioAccountingConfiguration
from msm_portfolios.contrib.prices.updaters import interpolate_daily_bars
from msm_portfolios.rebalance_strategy import ImmediateSignal, TargetWeightExecutionModel
from msm_portfolios.time_index.portfolios.accounting import (
    _new_ledger_tail,
    _validate_replay_against_existing,
)

from binance_connectors.funding.accounting import BinanceUsdmPerpetualFundingTerms
from binance_connectors.market_data.binance_bars_support import normalize_instrument_bars_frame
from binance_connectors.portfolios.accounting import (
    BinanceUsdmVariationMarginCashFlowModel,
    BinanceUsdmVariationMarginValuationModel,
    build_usdm_instrument_execution_specs,
)
from binance_connectors.portfolios.exposure import BinancePortfolioExposureMapping

DAYS = pd.date_range("2026-01-01", periods=5, tz="UTC")


def _usdm_models(assets):
    mappings = [
        BinancePortfolioExposureMapping(
            source_currency_identifier=asset,
            held_asset_identifier=asset,
            binance_symbol=asset + "USDT",
            contract_size=1,
            quantity_step=0.01,
            contract_unit=asset,
            settlement_asset_identifier="USDT",
            execution_terms_revision=asset.lower() * 64,
        )
        for asset in assets
    ]
    execution = TargetWeightExecutionModel(
        instrument_specs=build_usdm_instrument_execution_specs(mappings)
    )
    margin = BinanceUsdmVariationMarginCashFlowModel(
        valuation_asset_identifier="USDT",
        terms_by_asset_identifier={
            row.held_asset_identifier: BinanceUsdmPerpetualFundingTerms(
                settlement_asset_identifier=row.settlement_asset_identifier,
                contract_size=row.contract_size,
                quantity_step=row.quantity_step,
                quantity_unit=row.contract_unit,
                terms_version=row.execution_terms_revision,
            )
            for row in mappings
        },
    )
    return execution, margin


def _ledger(*, next_weights=None, correct_price=False, usdm=False):
    """The stored window ends on day 3. C gets its first price on day 4, before its signal."""
    days = DAYS[:3] if next_weights is None else DAYS
    targets = [(days[0], {"A": 0.5, "B": 0.5})]
    if next_weights is not None:
        targets.append((days[3], next_weights))
    keys = ["time_index", "signal_uid", "asset_identifier"]
    signals = pd.DataFrame(
        [
            (day + pd.Timedelta(hours=12), "signal", asset, weight)
            for day, weights in targets
            for asset, weight in weights.items()
        ],
        columns=[*keys, "signal_weight"],
    ).set_index(keys)
    assets = sorted({asset for _, weights in targets for asset in weights})
    rows = []
    for i, day in enumerate(days):
        for j, asset in enumerate(assets):
            if asset == "C" and i < 3:
                continue
            price = 100.0 + 2 * i + j
            if correct_price and i == 1 and asset == "A":
                price += 1
            rows.append((day, asset, price, "USDT", f"{asset}-{i}-{price}", day))
    marks = pd.DataFrame(
        rows,
        columns=[
            "time_index",
            "asset_identifier",
            "price",
            "price_asset_identifier",
            "source_revision",
            "observed_at",
        ],
    )
    strategy_options = {}
    valuation = MarketPriceValuationModel()
    lifecycle = ()
    inputs = {}
    if usdm:
        execution, margin = _usdm_models(assets)
        strategy_options["execution_model_instance"] = execution
        valuation = BinanceUsdmVariationMarginValuationModel()
        lifecycle = (margin,)
        inputs = {margin.model_identifier: {margin.dependency_name: marks}}
    return run_ledger(
        portfolio_identifier="membership",
        accounting_configuration=PortfolioAccountingConfiguration(
            initial_nav=1000.0,
            initial_state_time_index=days[0],
            position_valuation_model_instance=valuation,
            lifecycle_event_model_instances=lifecycle,
        ),
        valuation_asset_identifier="USDT",
        strategy=ImmediateSignal(
            calendar_events_instance=calendar_events_ref(),
            calendar_identifier=CALENDAR_IDENTIFIER,
            **strategy_options,
        ),
        signals=signals,
        marks=marks,
        lifecycle_inputs=inputs,
        valuation_times=tuple(days[1:]),
    ).ledger


@pytest.mark.parametrize(
    "weights", [{"A": 0.6, "B": 0.4}, {"A": 0.4, "B": 0.4, "C": 0.2}], ids=["reweight", "add-asset"]
)
@pytest.mark.parametrize("usdm", [False, True], ids=["spot", "usdm"])
def test_new_fills_leave_past_events_intact(weights, usdm):
    stored = _ledger(usdm=usdm)
    extended = _ledger(next_weights=weights, usdm=usdm)
    assert not stored.empty
    _validate_replay_against_existing(stored, extended)
    tail = _new_ledger_tail(stored, extended)
    assert not tail.empty and tail["time_index"].min() > stored["time_index"].max()
    fills = tail[tail["event_type"] == "execution"]
    assert set(weights) <= set(fills["asset_identifier"])
    repeated = _ledger(next_weights=weights, usdm=usdm)
    _validate_replay_against_existing(extended, repeated)
    assert _new_ledger_tail(extended, repeated).empty


def test_revising_an_existing_execution_price_still_requires_a_correction():
    original = _ledger()
    corrected = _ledger(correct_price=True)
    with pytest.raises(NotImplementedError, match="portfolio-tail replay"):
        _validate_replay_against_existing(original, corrected)


def test_second_daily_batch_distinguishes_missing_optional_fields_from_a_missing_bar():
    # The source supplies days 1, 2 and 4. Only the gap on day 3 should be filled.
    raw = pd.DataFrame(
        [
            dict(
                timestamp=DAYS[i],
                symbol="BTCUSDT",
                open=100 + i,
                high=103 + i,
                low=98 + i,
                close=101 + i,
                volume=1,
                trade_count=10,
                vwap=101 + i,
            )
            for i in (0, 1, 3)
        ]
    )
    bars = normalize_instrument_bars_frame(
        frame=raw,
        frequency_id="1d",
        asset_identifier_by_symbol={"BTCUSDT": "A"},
        last_update_by_asset_identifier={"A": DAYS[0]},
        period_cutoff=DAYS[-1],
    ).xs("A", level="asset_identifier")
    schedule = pd.DataFrame({"market_open": DAYS[:-1], "market_close": DAYS[1:]})
    first = interpolate_daily_bars(bars.iloc[:1].copy(), "ffill", schedule)
    later = bars.iloc[1:].copy()
    later[["trade_count", "vwap"]] = float("nan")
    result = interpolate_daily_bars(later, "ffill", schedule, last_observation=first)
    assert result["interpolated"].tolist() == [False, True, False]
    assert result["close"].tolist() == [102, 102, 104]
    assert result.loc[DAYS[-1], ["open", "high", "low"]].tolist() == [103, 106, 101]
