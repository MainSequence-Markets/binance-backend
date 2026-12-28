"""Run a strategy and book its fills offline, as a portfolio run does with its stored tables."""

from __future__ import annotations

from typing import Any

import pandas as pd
from msm_portfolios.accounting import PortfolioAccounting, PortfolioAccountingConfiguration
from msm_portfolios.rebalance_strategy import (
    ImmediateSignal,
    InstrumentExecutionSpec,
    TargetWeightExecutionModel,
    observed_prices,
)
from msm_portfolios.time_index import PortfolioEngine

from metatables import TimeIndexMetaTable, TimeIndexTableRef

CALENDAR_IDENTIFIER = "CRYPTO_24_7"


def always_open_sessions(first: Any, last: Any) -> pd.DataFrame:
    """The CRYPTO_24_7 session events published between two times: one session per UTC day."""

    end = pd.Timestamp(last)
    rows = []
    for day in pd.date_range(pd.Timestamp(first).floor("D"), end.floor("D"), freq="D"):
        for event_type, time_index in (
            ("market_open", day),
            ("market_close", day + pd.Timedelta(days=1)),
        ):
            if time_index <= end:
                rows.append(
                    (
                        time_index,
                        CALENDAR_IDENTIFIER,
                        "regular",
                        event_type,
                        day.date().isoformat(),
                    )
                )
    index = ["time_index", "calendar_identifier", "session_label", "event_type"]
    return pd.DataFrame(rows, columns=[*index, "local_date"]).set_index(index)


def calendar_events_ref() -> TimeIndexTableRef:
    return TimeIndexTableRef(
        output_table=TimeIndexMetaTable.model_construct(
            uid="00000000-0000-4000-8000-0000000000c1",
            data_source_uid="00000000-0000-4000-8000-0000000000d1",
        )
    )


def futures_strategy(
    asset_identifier: str, *, quote_asset_identifier: str, terms_version: str
) -> ImmediateSignal:
    """Trade one linear Future in whole contracts at its next observed price."""

    return ImmediateSignal(
        calendar_events_instance=calendar_events_ref(),
        calendar_identifier=CALENDAR_IDENTIFIER,
        execution_model_instance=TargetWeightExecutionModel(
            instrument_specs=(
                InstrumentExecutionSpec(
                    asset_identifier=asset_identifier,
                    quantity_unit="BTC",
                    target_measure="notional_weight",
                    contract_multiplier=1.0,
                    quantity_step=1.0,
                    price_asset_identifier=quote_asset_identifier,
                    settlement_style="variation_margin",
                    terms_version=terms_version,
                ),
            )
        ),
    )


def run_ledger(
    *,
    portfolio_identifier: str,
    accounting_configuration: PortfolioAccountingConfiguration,
    valuation_asset_identifier: str,
    strategy: ImmediateSignal,
    signals: pd.DataFrame,
    marks: pd.DataFrame,
    lifecycle_inputs: dict[str, dict[str, pd.DataFrame]],
    valuation_times: tuple[Any, ...],
) -> PortfolioAccounting:
    """Fill every signal at the first mark after it, then book the ledger."""

    start = pd.Timestamp(accounting_configuration.initial_state_time_index)
    end = pd.to_datetime(marks["time_index"], utc=True).max()
    fills = strategy.build_transitions(
        start=start,
        end=end,
        signal_observations=signals,
        observed_inputs={"calendar_events": always_open_sessions(start, end)},
        previous_state=None,
        fill_prices=observed_prices(marks, price_column="price"),
    )
    return PortfolioEngine.calculate_backtest(
        portfolio_identifier=portfolio_identifier,
        accounting_configuration=accounting_configuration,
        valuation_asset_identifier=valuation_asset_identifier,
        rebalance_strategy=strategy,
        rebalance_state=fills,
        valuation_observations=marks,
        lifecycle_inputs=lifecycle_inputs,
        valuation_times=valuation_times,
    )
