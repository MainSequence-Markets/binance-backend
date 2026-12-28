from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest
from ledger_backtest import futures_strategy, run_ledger
from msm_portfolios.accounting import PortfolioAccountingConfiguration
from msm_portfolios.time_index.portfolios.accounting import normalize_portfolio_event_ledger_frame

from src.funding.accounting import (
    BinanceUsdmPerpetualFundingCashFlowModel,
    BinanceUsdmPerpetualFundingTerms,
)
from src.portfolios.accounting import (
    BinanceUsdmVariationMarginCashFlowModel,
    BinanceUsdmVariationMarginValuationModel,
)
from src.portfolios.marks import (
    BinancePortfolioMarkConfig,
    BinancePortfolioMarks,
    BinancePortfolioMarkStorage,
    portfolio_mark_source_revision,
)
from src.portfolios.series_instances import BinancePortfolioEventLedgerStorage

BTC_PERPETUAL = "BTC/USDT__BINANCE_FUTURES"
USDT = "USDT__BINANCE"
TERMS_VERSION = "a" * 64


def _terms() -> BinanceUsdmPerpetualFundingTerms:
    return BinanceUsdmPerpetualFundingTerms(
        settlement_asset_identifier=USDT,
        contract_size=1.0,
        quantity_unit="BTC",
        quantity_step=1.0,
        terms_version=TERMS_VERSION,
    )


def test_portfolio_mark_contract_and_revision_are_stable() -> None:
    assert BinancePortfolioMarkStorage.__index_names__ == [
        "time_index",
        "asset_identifier",
    ]
    kwargs = {
        "source_identifier": "prices",
        "time_index": "2026-01-01T00:00:00Z",
        "asset_identifier": BTC_PERPETUAL,
        "price_column": "close",
        "price": 100.0,
        "observed_at": "2026-01-01T00:00:00Z",
    }
    assert portfolio_mark_source_revision(**kwargs) == portfolio_mark_source_revision(**kwargs)
    assert portfolio_mark_source_revision(
        **{**kwargs, "price": 101.0}
    ) != portfolio_mark_source_revision(**kwargs)


def test_a_carried_forward_price_is_no_mark() -> None:
    # A Future trades, and settles its margin, at a price Binance reported.
    prices = pd.DataFrame(
        [
            ("2026-01-01T00:00:00Z", BTC_PERPETUAL, 100.0, False),
            ("2026-01-02T00:00:00Z", BTC_PERPETUAL, 100.0, True),
            ("2026-01-03T00:00:00Z", BTC_PERPETUAL, 105.0, False),
        ],
        columns=["time_index", "asset_identifier", "close", "interpolated"],
    )
    prices["time_index"] = pd.to_datetime(prices["time_index"], utc=True)
    source = SimpleNamespace(
        get_df_between_dates=lambda **_: prices.set_index(["time_index", "asset_identifier"]),
        output_metadata=SimpleNamespace(uid="prices"),
    )
    marks = object.__new__(BinancePortfolioMarks)
    marks.mark_config = BinancePortfolioMarkConfig.model_construct(
        asset_list=[BTC_PERPETUAL],
        source_price_instance=source,
        price_asset_identifier=USDT,
        price_column="close",
    )
    marks.get_asset_dimension_range_map_great_or_equal = lambda: []
    marks.update_statistics = SimpleNamespace(filter_df_by_latest_value=lambda frame: frame)

    written = marks.update().reset_index()

    assert [when.day for when in written["time_index"]] == [1, 3]
    assert written["price"].tolist() == [100.0, 105.0]
    prices["interpolated"] = True
    assert marks.update().empty


def test_variation_margin_and_funding_are_each_recognized_once(monkeypatch) -> None:
    marks = pd.DataFrame(
        [
            ("2025-12-31T00:00:00Z", BTC_PERPETUAL, 100.0, USDT, "mark-0"),
            ("2026-01-01T00:00:00Z", BTC_PERPETUAL, 100.0, USDT, "mark-1"),
            ("2026-01-02T00:00:00Z", BTC_PERPETUAL, 110.0, USDT, "mark-2"),
            ("2026-01-03T00:00:00Z", BTC_PERPETUAL, 105.0, USDT, "mark-3"),
        ],
        columns=[
            "time_index",
            "asset_identifier",
            "price",
            "price_asset_identifier",
            "source_revision",
        ],
    )
    marks["observed_at"] = pd.to_datetime(marks["time_index"], utc=True)
    signals = pd.DataFrame(
        [
            (
                "2025-12-31T12:00:00Z",
                "position-aware-signal",
                BTC_PERPETUAL,
                1.0,
            )
        ],
        columns=[
            "time_index",
            "signal_uid",
            "asset_identifier",
            "signal_weight",
        ],
    ).set_index(["time_index", "signal_uid", "asset_identifier"])
    funding = pd.DataFrame(
        [
            (
                "2026-01-02T00:00:00Z",
                BTC_PERPETUAL,
                "funding-1",
                "funding-revision-1",
                "2026-01-02T00:00:00Z",
                0.01,
                110.0,
                "Regular",
            )
        ],
        columns=[
            "time_index",
            "asset_identifier",
            "source_event_identifier",
            "source_revision",
            "observed_at",
            "funding_rate",
            "mark_price",
            "rate_type",
        ],
    )
    terms = {BTC_PERPETUAL: _terms()}
    variation_margin = BinanceUsdmVariationMarginCashFlowModel(
        terms_by_asset_identifier=terms,
        valuation_asset_identifier=USDT,
    )
    funding_model = BinanceUsdmPerpetualFundingCashFlowModel(
        valuation_asset_identifier=USDT,
        terms_by_asset_identifier=terms,
    )
    accounting = run_ledger(
        portfolio_identifier="binance-position-aware-test",
        accounting_configuration=PortfolioAccountingConfiguration(
            initial_nav=1_000.0,
            initial_state_time_index="2025-12-31T00:00:00Z",
            position_valuation_model_instance=BinanceUsdmVariationMarginValuationModel(),
            lifecycle_event_model_instances=(variation_margin, funding_model),
        ),
        valuation_asset_identifier=USDT,
        strategy=futures_strategy(
            BTC_PERPETUAL, quote_asset_identifier=USDT, terms_version=TERMS_VERSION
        ),
        signals=signals,
        marks=marks,
        lifecycle_inputs={
            variation_margin.model_identifier: {variation_margin.dependency_name: marks},
            funding_model.model_identifier: {funding_model.dependency_name: funding},
        },
        valuation_times=(
            "2026-01-01T00:00:00Z",
            "2026-01-02T00:00:00Z",
            "2026-01-03T00:00:00Z",
        ),
    )

    summaries = accounting.ledger[accounting.ledger["record_kind"] == "valuation_summary"]
    recognized = summaries.groupby("event_type")["recognized_pnl"].sum()
    assert recognized["variation_margin"] == pytest.approx(50.0)
    assert recognized["perpetual_funding"] == pytest.approx(-11.0)
    assert accounting.state.cash["quantity"].sum() == pytest.approx(1_039.0)
    assert accounting.state.positions["quantity"].sum() == pytest.approx(10.0)

    # A stored event is checked against the digest taken before it was stored. The table gives
    # the state's schema version back as an integer, although cash records have none.
    normalize_portfolio_event_ledger_frame(
        accounting.ledger.assign(
            state_schema_version=accounting.ledger["state_schema_version"].astype("Int64")
        ),
        output_table=BinancePortfolioEventLedgerStorage,
    )

    economic = accounting.ledger[
        accounting.ledger["event_type"].isin(["variation_margin", "perpetual_funding", "execution"])
    ]
    assert set(economic["terms_version"].dropna()) == {TERMS_VERSION}

    from api.app.services import portfolio_resources as portfolio_service

    from metatables import TimeIndexTableRef
    from src.portfolios import execution as execution_module

    configuration = SimpleNamespace(
        uid="configuration-uid",
        exposure_type="usdm_perpetual",
        initial_nav=1_000.0,
    )
    monkeypatch.setattr(
        portfolio_service,
        "get_portfolio_configuration",
        lambda _uid: configuration,
    )
    monkeypatch.setattr(
        execution_module,
        "portfolio_unique_identifier",
        lambda _uid: "binance-position-aware-test",
    )
    # The ledger is read from this connector's own table.
    monkeypatch.setattr(
        BinancePortfolioEventLedgerStorage,
        "get_time_index_meta_table",
        classmethod(lambda cls: SimpleNamespace(uid="ledger-table-uid")),
    )
    monkeypatch.setattr(
        TimeIndexTableRef,
        "from_uid",
        staticmethod(
            lambda uid: SimpleNamespace(get_df_between_dates=lambda **_kwargs: accounting.ledger)
        ),
    )

    result = portfolio_service.portfolio_accounting_results(
        "configuration-uid",
        limit=250,
    )

    assert result["portfolio_identifier"] == "binance-position-aware-test"
    assert result["valuation_asset_identifier"] == USDT
    assert result["ledger_event_count"] > 0
    assert result["state"]
    assert result["cash_flows"]
    assert result["values"][-1]["nav"] == pytest.approx(1_039.0)
    assert result["weights"][0]["asset_identifier"] == BTC_PERPETUAL
    assert {"variation_margin", "perpetual_funding"} <= {
        row["event_type"] for row in result["attribution"]
    }
