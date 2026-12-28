"""What this connector gives ms-markets' ``run_portfolio``, and what it reports back.

The updaters are built offline: binding an output table is a MetaTables catalog lookup, and the
Markets calls that identify the calendar are replaced.
"""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace

import pandas as pd
import pytest

from metatables import TimeIndexMetaTable, TimeIndexTableRef
from src.data_nodes.binance_bars_storage import trade_time_bars_storage
from src.portfolios import execution
from src.portfolios.config import (
    DEFAULT_INITIAL_NAV,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    PORTFOLIO_HISTORY_START,
)
from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal
from src.portfolios.valuation import PortfolioValuationResolver, PortfolioValuationRoute

BTC, ETH, USDT = "BTC__BINANCE", "ETH__BINANCE", "USDT__BINANCE"
BTC_USDT, ETH_USDT = "BTC/USDT__BINANCE", "ETH/USDT__BINANCE"
SIGNAL_START = dt.datetime(2026, 3, 5, 12, tzinfo=dt.UTC)


@pytest.fixture
def offline(monkeypatch) -> list[list[str]]:
    import metatables.updaters.updaters as updaters_module
    from src.portfolios import calendar
    from src.portfolios.series_instances import BinanceInterpolatedPrices1dStorage

    linked: list[list[str]] = []
    monkeypatch.setattr(
        updaters_module, "ensure_registered_output_table", lambda table, context: table
    )
    monkeypatch.setattr(
        BinanceInterpolatedPrices1dStorage,
        "get_time_index_meta_table",
        classmethod(lambda cls: SimpleNamespace(cadence="1d")),
    )
    monkeypatch.setattr(
        TimeIndexTableRef,
        "from_uid",
        classmethod(
            lambda cls, uid: cls(
                output_table=TimeIndexMetaTable.model_construct(
                    uid=uid,
                    data_source_uid="00000000-0000-4000-8000-0000000000d1",
                    physical_table_name=trade_time_bars_storage("1d").__table__.name,
                    cadence="1d",
                )
            )
        ),
    )
    monkeypatch.setattr(
        calendar,
        "ensure_crypto_24_7_calendar",
        lambda: SimpleNamespace(uid="calendar", unique_identifier=PORTFOLIO_CALENDAR_IDENTIFIER),
    )
    monkeypatch.setattr(
        calendar,
        "link_assets_to_crypto_24_7_calendar",
        lambda identifiers: linked.append(list(identifiers)),
    )
    return linked


def _resolved(**configuration) -> execution.ResolvedPortfolioConfiguration:
    signal_configuration = SimpleNamespace(
        uid=uuid.UUID(int=1),
        name="Top 2",
        universe_uid=uuid.UUID(int=2),
        derived_universe_uid=None,
        weighting_method="market_cap",
        maximum_forward_fill_seconds=172_800,
    )
    return execution.ResolvedPortfolioConfiguration(
        configuration=SimpleNamespace(
            **{
                "uid": uuid.UUID(int=10),
                "name": "Top 2 portfolio",
                "description": None,
                "exposure_type": "spot_currency",
                "initial_nav": None,
                "commission_fee": 0.001,
                "valuation_column": "close",
                "valuation_maximum_staleness_seconds": 172_800,
                "fail_on_missing_prices": True,
                "portfolio_uid": None,
                **configuration,
            }
        ),
        signal_configuration=signal_configuration,
        rebalance_configuration=SimpleNamespace(
            calendar_identifier=PORTFOLIO_CALENDAR_IDENTIFIER,
            session_label="regular",
            rebalance_event="market_open",
            event_offset_seconds=0,
            rebalance_cadence="every_session",
            rebalance_weekday=0,
        ),
        signal_uid=build_universe_market_cap_signal(signal_configuration).signal_uid,
        signal_start_time=SIGNAL_START,
        held_asset_identifiers=(BTC, ETH),
        source_price_asset_identifiers=(BTC_USDT, ETH_USDT),
        quote_asset_identifier=USDT,
        bars_time_index_meta_table_uid="00000000-0000-4000-8000-0000000000b1",
        valuation_resolver=PortfolioValuationResolver(
            [PortfolioValuationRoute(BTC, BTC_USDT), PortfolioValuationRoute(ETH, ETH_USDT)],
            quote_asset_identifier=USDT,
        ),
    )


def test_a_spot_run_reads_its_signal_and_values_held_currencies(offline) -> None:
    from msm_portfolios.rebalance_strategy.immediate_signal import SESSION_EVENT_TYPES

    from src.portfolios.series_instances import (
        BinanceInterpolatedPrices1dStorage,
        BinancePortfolioCalendarEventsStorage,
        BinanceSignalWeightsStorage,
    )

    plan = execution.build_portfolio_run(_resolved())
    build = plan.portfolio_configuration.portfolio_build_configuration
    weights = build.backtesting_weights_configuration
    signal, strategy = weights.signal_weights_instance, weights.rebalance_strategy_instance
    prices = build.valuation_source_instance

    # The signal's own Job computes it; the run reads the history of every Asset it weighted.
    assert signal.output_table is BinanceSignalWeightsStorage
    assert signal.get_asset_list() == [BTC, ETH]
    assert signal._calculate_signal_weights().empty

    assert prices.output_table is BinanceInterpolatedPrices1dStorage
    assert prices._price_asset_by_held_asset == {BTC: BTC_USDT, ETH: ETH_USDT}
    assert (build.valuation_asset_identifier, build.valuation_column) == (USDT, "close")
    assert offline == [[BTC_USDT, ETH_USDT]]

    # A trade waits for an open session, so the strategy reads opens and closes.
    events = strategy.calendar_events_instance
    assert events.output_table is BinancePortfolioCalendarEventsStorage
    assert tuple(events.config.event_types) == tuple(SESSION_EVENT_TYPES)
    assert [model.rate for model in strategy.execution_cost_model_instances] == [0.001]

    accounting = build.accounting_configuration
    assert accounting.initial_nav == DEFAULT_INITIAL_NAV
    assert pd.Timestamp(accounting.initial_state_time_index) == pd.Timestamp("2026-03-05", tz="UTC")
    assert plan.calendar_uid == "calendar"
    assert plan.unique_identifier == execution.portfolio_unique_identifier(uuid.UUID(int=10))


def test_a_usdm_run_needs_an_initial_nav(offline) -> None:
    with pytest.raises(ValueError, match="requires initial_nav"):
        execution.build_portfolio_run(_resolved(exposure_type="usdm_perpetual"))
    with pytest.raises(ValueError, match="Unsupported portfolio exposure_type 'margin'"):
        execution.build_portfolio_run(_resolved(exposure_type="margin"))
    assert offline == []


def test_every_portfolio_shares_one_update_of_the_calendar_events(offline) -> None:
    def events(**kwargs):
        return execution.portfolio_calendar_events(
            calendar_identifier=PORTFOLIO_CALENDAR_IDENTIFIER, **kwargs
        )

    assert events().update_hash == events().update_hash
    assert events().config.offset_start == PORTFOLIO_HISTORY_START
    assert events(session_label="late").update_hash != events().update_hash


@pytest.mark.parametrize(
    ("signal_start", "opening"),
    [
        ("2026-03-05T12:00:00Z", "2026-03-05T00:00:00Z"),
        ("2026-03-05T00:00:00.000001Z", "2026-03-05T00:00:00Z"),
        # The first price before the signal is the previous midnight's.
        ("2026-03-05T00:00:00Z", "2026-03-04T00:00:00Z"),
        ("2026-03-05T01:00:00+02:00", "2026-03-04T00:00:00Z"),
    ],
)
def test_a_ledger_opens_at_the_last_midnight_before_its_signal(signal_start, opening) -> None:
    assert execution.ledger_opening(
        dt.datetime.fromisoformat(signal_start)
    ) == dt.datetime.fromisoformat(opening)


def test_a_run_reports_what_it_published() -> None:
    published = SimpleNamespace(
        written=4, row_count=6, last_time=pd.Timestamp("2026-03-06T00:00:00Z")
    )
    summary = execution.PortfolioExecutionResult(
        configuration_uid="configuration",
        signal_uid="signal",
        portfolio_uid="portfolio",
        portfolio_unique_identifier="PORTFOLIO",
        exposure_type="spot_currency",
        portfolio_weights=published,
        portfolio_values=None,
        first_rebalance=True,
    ).summary()

    assert summary["portfolio_weights"]["written"] == 4
    assert summary["portfolio_weights"]["row_count"] == 6
    assert summary["portfolio_values"] == {"written": 0}
    assert summary["first_rebalance"] is True
