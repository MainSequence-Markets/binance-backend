from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest
from msm_portfolios.accounting import PortfolioAccountingConfiguration
from msm_portfolios.data_nodes import PortfolioEngine
from msm_portfolios.rebalance_strategy import (
    ImmediateSignal,
    InstrumentExecutionSpec,
    TargetWeightExecutionModel,
)

from src.funding.accounting import (
    BinanceUsdmPerpetualFundingCashFlowModel,
    BinanceUsdmPerpetualFundingTerms,
)
from src.portfolios.accounting import (
    BinanceUsdmVariationMarginCashFlowModel,
    BinanceUsdmVariationMarginValuationModel,
)
from src.portfolios.marks import (
    BinancePortfolioMarkStorage,
    portfolio_mark_source_revision,
)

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


def test_variation_margin_and_funding_are_each_recognized_once(monkeypatch) -> None:
    marks = pd.DataFrame(
        [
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
                "2026-01-01T00:00:00Z",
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
    configuration = PortfolioAccountingConfiguration(
        valuation_asset_identifier=USDT,
        initial_nav=1_000.0,
        initial_state_time_index="2025-12-31T00:00:00Z",
        position_valuation_model_instance=(BinanceUsdmVariationMarginValuationModel()),
        lifecycle_event_model_instances=(
            variation_margin,
            funding_model,
        ),
    )
    strategy = ImmediateSignal(
        execution_model_instance=TargetWeightExecutionModel(
            instrument_specs=(
                InstrumentExecutionSpec(
                    asset_identifier=BTC_PERPETUAL,
                    quantity_unit="BTC",
                    target_measure="notional_weight",
                    contract_multiplier=1.0,
                    quantity_step=1.0,
                    price_asset_identifier=USDT,
                    settlement_style="variation_margin",
                    terms_version=TERMS_VERSION,
                ),
            )
        )
    )

    accounting = PortfolioEngine.calculate_backtest(
        portfolio_identifier="binance-position-aware-test",
        accounting_configuration=configuration,
        rebalance_strategy=strategy,
        signal_observations=signals,
        rebalance_inputs={},
        valuation_observations=marks,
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

    economic = accounting.ledger[
        accounting.ledger["event_type"].isin(["variation_margin", "perpetual_funding", "execution"])
    ]
    assert set(economic["terms_version"].dropna()) == {TERMS_VERSION}

    from api.app.services import portfolio_resources as portfolio_service

    from metatables import TimeIndexTableRef
    from src.portfolios import execution as execution_module
    from src.portfolios.series_instances import provider_portfolio_event_ledger_storage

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
    # The ledger is read from this connector's instance.
    monkeypatch.setattr(
        provider_portfolio_event_ledger_storage(),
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
