from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import ClassVar
from urllib.parse import parse_qs, urlparse

import pandas as pd
import pytest
from ledger_backtest import futures_strategy, run_ledger
from msm.models import AssetTable
from msm_portfolios.accounting import (
    AccountingStateView,
    MarketPriceValuationModel,
    PortfolioAccounting,
    PortfolioAccountingConfiguration,
    PositionValuationModel,
    ValuationResult,
    project_cash_flows,
)

from binance_connectors.funding.accounting import (
    BinanceUsdmPerpetualFundingCashFlowModel,
    BinanceUsdmPerpetualFundingTerms,
)
from binance_connectors.funding.data_node import (
    BinancePerpetualFundingRateConfig,
    fetch_binance_usdm_funding_history,
    normalize_funding_history_payload,
)
from binance_connectors.funding.storage import BinancePerpetualFundingRateStorage

BTC_PERPETUAL = "BTC/USDT__BINANCE_FUTURES"
USDT = "USDT__BINANCE"
FUNDING_TIME = pd.Timestamp("2026-01-02T08:00:00Z")


class _VariationMarginValuationModel(PositionValuationModel):
    model_identifier: ClassVar[str] = "tests.binance_variation_margin"
    model_version: ClassVar[str] = "1"

    def value(
        self,
        *,
        state: AccountingStateView,
        time_index: pd.Timestamp,
        valuation_asset_identifier: str,
        valuation_observations: pd.DataFrame,
        fx_observations: pd.DataFrame,
    ) -> ValuationResult:
        cash_state = AccountingStateView(
            positions=state.positions.iloc[0:0].copy(),
            cash=state.cash,
            obligations=state.obligations,
            lifecycle_state=state.lifecycle_state,
            execution_progress=state.execution_progress,
            state_identifier=state.state_identifier,
        )
        return MarketPriceValuationModel(maximum_staleness=dt.timedelta(days=2)).value(
            state=cash_state,
            time_index=time_index,
            valuation_asset_identifier=valuation_asset_identifier,
            valuation_observations=valuation_observations,
            fx_observations=fx_observations,
        )


def _funding_frame(rate: float = 0.001, mark_price: float = 51_000.0) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "time_index": FUNDING_TIME,
                "asset_identifier": BTC_PERPETUAL,
                "source_event_identifier": "BTCUSDT:1767340800000:Regular",
                "source_revision": "revision-1",
                "observed_at": FUNDING_TIME,
                "funding_rate": rate,
                "mark_price": mark_price,
                "rate_type": "Regular",
            }
        ]
    )


def test_funding_terms_require_canonical_execution_revision() -> None:
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        BinanceUsdmPerpetualFundingTerms(
            settlement_asset_identifier=USDT,
            contract_size=1.0,
            quantity_unit="BTC",
            quantity_step=0.001,
            terms_version="NOT-A-REVISION",
        )


def _model() -> BinanceUsdmPerpetualFundingCashFlowModel:
    return BinanceUsdmPerpetualFundingCashFlowModel(
        valuation_asset_identifier=USDT,
        terms_by_asset_identifier={
            BTC_PERPETUAL: BinanceUsdmPerpetualFundingTerms(
                settlement_asset_identifier=USDT,
                contract_size=1.0,
                quantity_unit="BTC",
                quantity_step=0.001,
                terms_version="a" * 64,
            )
        },
    )


def _accounting(
    quantity: float,
    rate: float = 0.001,
    *,
    close_at_funding_time: bool = False,
    funding_frame: pd.DataFrame | None = None,
) -> PortfolioAccounting:
    prices = pd.DataFrame(
        [
            ("2026-01-01T00:00:00Z", 50_000.0, "price-0"),
            ("2026-01-02T00:00:00Z", 50_000.0, "price-1"),
            (FUNDING_TIME, 51_000.0, "price-2"),
        ],
        columns=["time_index", "price", "source_revision"],
    ).assign(asset_identifier=BTC_PERPETUAL, price_asset_identifier=USDT)
    # Each signal fills at the first price after it: the position opens at midnight, and closes
    # at the funding time.
    weights = [("2026-01-01T12:00:00Z", quantity * 50_000.0 / 120_000.0)]
    if close_at_funding_time:
        weights.append(("2026-01-02T04:00:00Z", 0.0))
    signals = (
        pd.DataFrame(weights, columns=["time_index", "signal_weight"])
        .assign(signal_uid="funding-test-signal", asset_identifier=BTC_PERPETUAL)
        .set_index(["time_index", "signal_uid", "asset_identifier"])
    )
    funding_model = _model()
    return run_ledger(
        portfolio_identifier=f"funding-{quantity}",
        accounting_configuration=PortfolioAccountingConfiguration(
            initial_nav=120_000.0,
            initial_state_time_index="2026-01-01T00:00:00Z",
            position_valuation_model_instance=_VariationMarginValuationModel(),
            lifecycle_event_model_instances=(funding_model,),
        ),
        valuation_asset_identifier=USDT,
        strategy=futures_strategy(
            BTC_PERPETUAL,
            quote_asset_identifier=USDT,
            terms_version="binance-usdm-test-v1",
        ),
        signals=signals,
        marks=prices,
        lifecycle_inputs={
            funding_model.model_identifier: {
                funding_model.dependency_name: (
                    funding_frame if funding_frame is not None else _funding_frame(rate=rate)
                )
            }
        },
        valuation_times=(FUNDING_TIME,),
    )


def test_funding_storage_uses_future_asset_event_revision_grain() -> None:
    assert BinancePerpetualFundingRateStorage.__index_names__ == [
        "time_index",
        "asset_identifier",
        "source_event_identifier",
        "source_revision",
    ]
    foreign_key = next(
        iter(BinancePerpetualFundingRateStorage.__table__.c.asset_identifier.foreign_keys)
    )
    assert foreign_key.column is AssetTable.__table__.c.unique_identifier


def test_funding_config_requires_explicit_registered_asset_scope() -> None:
    with pytest.raises(ValueError, match="explicit asset_list"):
        BinancePerpetualFundingRateConfig(asset_list=None)


def test_binance_history_normalizes_regular_and_special_events() -> None:
    funding_time_ms = int(FUNDING_TIME.timestamp() * 1000)
    frame = normalize_funding_history_payload(
        [
            {
                "symbol": "BTCUSDT",
                "fundingRate": "0.0001",
                "fundingTime": funding_time_ms,
                "markPrice": "50000.25",
                "rateType": "Regular",
            },
            {
                "symbol": "BTCUSDT",
                "fundingRate": "0.0002",
                "fundingTime": funding_time_ms,
                "markPrice": "50000.25",
                "rateType": "Special",
            },
        ],
        asset_identifier=BTC_PERPETUAL,
        expected_symbol="BTCUSDT",
        start=FUNDING_TIME,
        end=FUNDING_TIME,
    )

    assert len(frame) == 2
    assert set(frame.reset_index()["rate_type"]) == {"Regular", "Special"}
    assert set(frame.reset_index()["observed_at"]) == {FUNDING_TIME}
    assert not frame.index.has_duplicates
    # MetaTables refuses a time index of another resolution, such as Binance's milliseconds.
    assert str(frame.reset_index()["time_index"].dtype) == "datetime64[ns, UTC]"


def test_binance_history_request_is_scoped_and_inclusive() -> None:
    requested: list[str] = []
    funding_time_ms = int(FUNDING_TIME.timestamp() * 1000)

    def fetcher(url: str, *, source_name: str):
        requested.append(url)
        assert "BTCUSDT" in source_name
        return [
            {
                "symbol": "BTCUSDT",
                "fundingRate": "-0.00025",
                "fundingTime": funding_time_ms,
                "markPrice": "51000",
            }
        ]

    frame = fetch_binance_usdm_funding_history(
        symbol="BTCUSDT",
        asset_identifier=BTC_PERPETUAL,
        start=FUNDING_TIME,
        end=FUNDING_TIME,
        fetcher=fetcher,
    )

    assert len(requested) == 1
    assert "symbol=BTCUSDT" in requested[0]
    assert f"startTime={funding_time_ms}" in requested[0]
    assert f"endTime={funding_time_ms}" in requested[0]
    assert frame.iloc[0]["funding_rate"] == pytest.approx(-0.00025)


def test_binance_history_pagination_repeats_and_deduplicates_boundary(
    monkeypatch,
) -> None:
    monkeypatch.setattr("binance_connectors.funding.data_node.FUNDING_HISTORY_LIMIT", 2)
    event_times = [FUNDING_TIME + pd.Timedelta(hours=offset) for offset in (0, 8, 16)]
    payloads = [
        {
            "symbol": "BTCUSDT",
            "fundingRate": "0.0001",
            "fundingTime": int(timestamp.timestamp() * 1000),
            "markPrice": "51000",
        }
        for timestamp in event_times
    ]
    requested_starts: list[int] = []

    def fetcher(url: str, *, source_name: str):
        del source_name
        start_ms = int(parse_qs(urlparse(url).query)["startTime"][0])
        requested_starts.append(start_ms)
        return [row for row in payloads if row["fundingTime"] >= start_ms][:2]

    frame = fetch_binance_usdm_funding_history(
        symbol="BTCUSDT",
        asset_identifier=BTC_PERPETUAL,
        start=event_times[0].to_pydatetime(),
        end=event_times[-1].to_pydatetime(),
        fetcher=fetcher,
    )

    assert requested_starts == [row["fundingTime"] for row in payloads]
    assert len(frame) == 3
    assert not frame.index.has_duplicates


def test_an_update_starts_after_each_futures_latest_event(monkeypatch) -> None:
    # Funding rows are also indexed by event and revision, so one Future's progress is nested.
    import metatables.updaters.updaters as updaters_module
    from binance_connectors.funding import data_node
    from metatables import UpdateStatistics

    monkeypatch.setattr(
        updaters_module, "ensure_registered_output_table", lambda table, context: table
    )
    earlier = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    latest = dt.datetime(2026, 1, 2, 8, tzinfo=dt.UTC)
    node = data_node.BinancePerpetualFundingRateDataNode(
        config=data_node.BinancePerpetualFundingRateConfig(
            asset_list=[BTC_PERPETUAL, "ETH/USDT__BINANCE_FUTURES"]
        )
    )
    node._asset_bindings = {
        identifier: data_node.BinanceFundingAssetBinding(
            asset_identifier=identifier, binance_symbol=symbol
        )
        for identifier, symbol in (
            (BTC_PERPETUAL, "BTCUSDT"),
            ("ETH/USDT__BINANCE_FUTURES", "ETHUSDT"),
        )
    }
    node.update_statistics = UpdateStatistics(
        index_progress={
            BTC_PERPETUAL: {"event-2": {"revision-1": latest}, "event-1": {"revision-1": earlier}}
        }
    )
    starts: dict[str, dt.datetime] = {}
    monkeypatch.setattr(
        data_node,
        "fetch_binance_usdm_funding_history",
        lambda **request: starts.update({request["symbol"]: request["start"]}) or pd.DataFrame(),
    )

    assert node.update().empty
    assert starts == {
        "BTCUSDT": latest + dt.timedelta(milliseconds=1),
        "ETHUSDT": node.get_offset_start(),
    }


@pytest.mark.parametrize(
    ("quantity", "rate", "expected"),
    [
        (2.0, 0.001, -102.0),
        (-2.0, 0.001, 102.0),
        (2.0, -0.001, 102.0),
        (-2.0, -0.001, -102.0),
    ],
)
def test_funding_cash_flow_sign_uses_pre_event_signed_position(
    quantity: float, rate: float, expected: float
) -> None:
    accounting = _accounting(quantity, rate)
    funding = accounting.ledger[
        (accounting.ledger["event_type"] == "perpetual_funding")
        & (accounting.ledger["record_kind"] == "cash_delta")
    ].iloc[0]

    assert funding["quantity_delta"] == pytest.approx(expected)
    summary = accounting.ledger[
        (accounting.ledger["event_type"] == "perpetual_funding")
        & (accounting.ledger["record_kind"] == "valuation_summary")
    ].iloc[0]
    assert summary["recognized_pnl"] == pytest.approx(expected)


def test_funding_is_a_derived_cash_flow_and_changes_nav_without_rebalance() -> None:
    accounting = _accounting(2.0)
    cash_flows = project_cash_flows(accounting.ledger).reset_index()
    funding = cash_flows[cash_flows["cash_flow_type"] == "perpetual_funding"].iloc[0]
    summary = accounting.ledger[
        (accounting.ledger["event_type"] == "perpetual_funding")
        & (accounting.ledger["record_kind"] == "valuation_summary")
    ].iloc[0]

    assert funding["asset_identifier"] == USDT
    assert funding["amount"] == pytest.approx(-102.0)
    assert summary["nav_before"] == pytest.approx(120_000.0)
    assert summary["nav_after"] == pytest.approx(119_898.0)


def test_same_timestamp_funding_uses_position_before_closing_execution() -> None:
    accounting = _accounting(2.0, close_at_funding_time=True)
    cash_flows = project_cash_flows(accounting.ledger).reset_index()
    funding = cash_flows[cash_flows["cash_flow_type"] == "perpetual_funding"].iloc[0]

    assert funding["amount"] == pytest.approx(-102.0)


def test_multiple_funding_revisions_block_until_upstream_correction_replay() -> None:
    old = _funding_frame(rate=0.001)
    corrected = _funding_frame(rate=0.002).assign(
        source_revision="revision-2",
    )
    with pytest.raises(ValueError, match="correction-tail replay"):
        _accounting(
            2.0,
            funding_frame=pd.concat([old, corrected], ignore_index=True),
        )


def test_usdm_rejects_signals_before_settlement_mark_coverage():
    from binance_connectors.funding.data_node import BinancePerpetualFundingRateDataNode
    from binance_connectors.portfolios.perpetuals import perpetual_accounting

    start = BinancePerpetualFundingRateDataNode.OFFSET_START
    assert start == dt.datetime(2023, 10, 31, 8, tzinfo=dt.UTC)
    early = SimpleNamespace(signal_start_time=start - dt.timedelta(milliseconds=1))
    with pytest.raises(ValueError, match="settled funding mark coverage"):
        perpetual_accounting(early, None, dt.timedelta(days=1))


def test_usdm_missing_mark_in_covered_window_still_fails():
    def fetcher(url, *, source_name):
        return [
            {
                "symbol": "BTCUSDT",
                "fundingTime": int(FUNDING_TIME.timestamp() * 1000),
                "fundingRate": "0.001",
                "markPrice": "",
            }
        ]

    with pytest.raises(ValueError, match="Invalid Binance funding row"):
        fetch_binance_usdm_funding_history(
            symbol="BTCUSDT",
            asset_identifier=BTC_PERPETUAL,
            start=FUNDING_TIME,
            end=FUNDING_TIME,
            fetcher=fetcher,
        )
