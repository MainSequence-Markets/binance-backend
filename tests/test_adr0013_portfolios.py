from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest
from api.app.portfolio_schemas import JobSettingsRequest, PortfolioCreateRequest

from src.market_data.configurations import BinanceBarsConfigurationTable
from src.portfolios.configurations import (
    BinanceMarketCapPortfolioConfigurationTable,
    BinanceMarketCapSignalConfigurationTable,
    PortfolioRebalanceConfigurationTable,
    project_portfolio_configuration_models,
)
from src.portfolios.execution import portfolio_unique_identifier
from src.portfolios.universe_market_cap_signal import build_market_cap_signal_frame
from src.portfolios.valuation import PortfolioValuationResolver, PortfolioValuationRoute

BTC = "BTC__BINANCE"
ETH = "ETH__BINANCE"
OLD = "OLD__BINANCE"
USDT = "USDT__BINANCE"
BTC_USDT = "BTC/USDT__BINANCE"
ETH_USDT = "ETH/USDT__BINANCE"
OBSERVED_AT = pd.Timestamp("2026-09-10T12:00:00Z")


def _market_caps(rows: list[tuple[str, float]]) -> pd.DataFrame:
    index = pd.MultiIndex.from_tuples(
        [(OBSERVED_AT, asset) for asset, _value in rows],
        names=["time_index", "asset_identifier"],
    )
    return pd.DataFrame({"market_cap": [value for _asset, value in rows]}, index=index)


def test_configuration_tables_own_intent_but_not_job_settings() -> None:
    assert project_portfolio_configuration_models() == [
        BinanceMarketCapSignalConfigurationTable,
        PortfolioRebalanceConfigurationTable,
        BinanceMarketCapPortfolioConfigurationTable,
    ]
    forbidden = {
        "schedule_type",
        "schedule_every",
        "schedule_period",
        "schedule_expression",
        "schedule_timezone",
        "cpu_request",
        "memory_request",
        "max_runtime_seconds",
        "spot",
        "environment_uid",
        "signal_uid",
    }
    for table in project_portfolio_configuration_models():
        assert forbidden.isdisjoint(table.__table__.columns.keys())


def test_api_nests_job_settings_and_never_accepts_environment() -> None:
    request = PortfolioCreateRequest(
        name="Top crypto",
        signal_configuration_uid="signal",
        bars_configuration_uid="bars",
        rebalance_configuration_uid="rebalance",
        valuation_quote_asset_uid="quote",
        job=JobSettingsRequest(schedule_type="interval", schedule_every=1, schedule_period="days"),
    )

    assert "job" in request.model_dump()
    assert "environment" not in request.model_dump()


def _bind_signal_storage(monkeypatch) -> None:
    from msm_portfolios.data_nodes.signals.storage import SignalWeightsStorage

    from mainsequence.client.metatables import TimeIndexMetaTable

    metadata = TimeIndexMetaTable(
        uid="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        data_source_uid="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
        identifier="SignalWeightsTS",
        management_mode="platform_managed",
        physical_table_name="ms_markets__signalweightsts",
        cadence="1d",
    )
    monkeypatch.setattr(
        SignalWeightsStorage,
        "get_time_index_meta_table",
        classmethod(lambda cls: metadata),
    )
    monkeypatch.setattr(
        SignalWeightsStorage,
        "get_meta_table_uid",
        classmethod(lambda cls: metadata.uid),
    )
    monkeypatch.setattr(
        SignalWeightsStorage,
        "get_data_source_uid",
        classmethod(lambda cls: metadata.data_source_uid),
    )


def test_signal_identity_excludes_human_and_job_fields_but_includes_semantics(
    monkeypatch,
) -> None:
    from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

    _bind_signal_storage(monkeypatch)

    semantics = {
        "universe_uid": "11111111-1111-1111-1111-111111111111",
        "weighting_method": "market_cap",
        "maximum_forward_fill_seconds": 172_800,
    }
    first = build_universe_market_cap_signal(
        SimpleNamespace(**semantics, name="first", job_uid=None)
    )
    renamed = build_universe_market_cap_signal(
        SimpleNamespace(
            **semantics,
            name="renamed",
            job_uid="33333333-3333-3333-3333-333333333333",
        )
    )
    changed = build_universe_market_cap_signal(
        SimpleNamespace(
            **{**semantics, "maximum_forward_fill_seconds": 86_400},
            name="first",
            job_uid=None,
        )
    )

    assert first.signal_uid == renamed.signal_uid
    assert first.signal_uid != changed.signal_uid


def test_signal_resolves_the_single_market_cap_table_internally(monkeypatch) -> None:
    from mainsequence.meta_tables import TimeIndexTableRef
    from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

    requested: list[str] = []
    dependency = object()
    _bind_signal_storage(monkeypatch)
    monkeypatch.setattr(
        TimeIndexTableRef,
        "from_uid",
        staticmethod(lambda uid: requested.append(str(uid)) or dependency),
    )
    monkeypatch.setattr(
        BaseCurrencyMarketCapStorage,
        "get_time_index_meta_table",
        classmethod(
            lambda cls: SimpleNamespace(
                uid="22222222-2222-2222-2222-222222222222"
            )
        ),
    )
    configuration = SimpleNamespace(
        universe_uid="11111111-1111-1111-1111-111111111111",
        weighting_method="market_cap",
        maximum_forward_fill_seconds=172_800,
    )

    assert build_universe_market_cap_signal(configuration).dependencies() == {
        "market_cap_source": dependency
    }
    assert requested == ["22222222-2222-2222-2222-222222222222"]


def test_user_configurations_never_store_raw_time_index_meta_table_uids() -> None:
    assert "market_cap_time_index_meta_table_uid" not in (
        BinanceMarketCapSignalConfigurationTable.__table__.columns
    )
    assert "source_bars_time_index_meta_table_uid" not in (
        BinanceMarketCapPortfolioConfigurationTable.__table__.columns
    )
    bars_column = BinanceMarketCapPortfolioConfigurationTable.__table__.columns[
        "bars_configuration_uid"
    ]
    assert bars_column.foreign_keys
    assert next(iter(bars_column.foreign_keys)).column.table is BinanceBarsConfigurationTable.__table__


def test_market_cap_signal_is_complete_proportional_and_liquidates_removals() -> None:
    frame = build_market_cap_signal_frame(
        _market_caps([(BTC, 60.0), (ETH, 40.0)]),
        current_asset_identifiers=[BTC, ETH],
        previous_asset_identifiers=[BTC, ETH, OLD],
        required_observation_at=OBSERVED_AT,
    )

    assert list(frame.index.get_level_values("time_index").unique()) == [OBSERVED_AT]
    assert frame["signal_weight"].to_dict() == {
        (OBSERVED_AT, BTC): 0.6,
        (OBSERVED_AT, ETH): 0.4,
        (OBSERVED_AT, OLD): 0.0,
    }


@pytest.mark.parametrize(
    ("rows", "assets", "message"),
    [
        ([(BTC, 1.0)], [BTC, ETH], "does not exactly match"),
        ([(BTC, 1.0), (BTC, 2.0)], [BTC], "duplicate"),
        ([(BTC, -1.0)], [BTC], "invalid values"),
        ([(BTC, float("nan"))], [BTC], "invalid values"),
        ([(BTC, 0.0), (ETH, 0.0)], [BTC, ETH], "strictly positive"),
    ],
)
def test_market_cap_signal_rejects_ambiguous_or_invalid_batches(
    rows: list[tuple[str, float]], assets: list[str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        build_market_cap_signal_frame(_market_caps(rows), current_asset_identifiers=assets)


def test_market_cap_signal_empty_increment_does_not_republish() -> None:
    result = build_market_cap_signal_frame(
        _market_caps([(BTC, 1.0)]),
        current_asset_identifiers=[BTC],
        last_published_at=OBSERVED_AT,
    )

    assert result.empty


def test_quote_mapping_keeps_source_pairs_and_adds_in_memory_cash_value() -> None:
    resolver = PortfolioValuationResolver(
        [
            PortfolioValuationRoute(BTC, BTC_USDT),
            PortfolioValuationRoute(ETH, ETH_USDT),
        ],
        quote_asset_identifier=USDT,
    )
    source = pd.DataFrame(
        {"close": [100.0, 20.0]},
        index=pd.MultiIndex.from_tuples(
            [(OBSERVED_AT, BTC_USDT), (OBSERVED_AT, ETH_USDT)],
            names=["time_index", "asset_identifier"],
        ),
    )

    mapped = resolver.build_portfolio_valuation_frame(source)

    assert resolver.required_source_asset_identifiers([BTC, ETH, USDT]) == [
        BTC_USDT,
        ETH_USDT,
    ]
    assert mapped.loc[(OBSERVED_AT, BTC), "close"] == 100.0
    assert mapped.loc[(OBSERVED_AT, ETH), "close"] == 20.0
    assert mapped.loc[(OBSERVED_AT, USDT), "close"] == 1.0
    assert BTC_USDT not in mapped.index.get_level_values("asset_identifier")
    assert source.loc[(OBSERVED_AT, BTC_USDT), "close"] == 100.0


def test_portfolio_identity_is_configuration_owned() -> None:
    uid = "12345678-1234-5678-1234-567812345678"
    assert portfolio_unique_identifier(uid) == (
        "BINANCE_MCAP_PORTFOLIO__12345678123456781234567812345678"
    )


def test_materialized_portfolio_semantics_require_new_configuration(monkeypatch) -> None:
    from src.portfolios import configurations

    current = SimpleNamespace(
        portfolio_uid="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        valuation_quote_asset_uid="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    )
    monkeypatch.setattr(configurations, "get_portfolio_configuration", lambda _uid: current)

    with pytest.raises(ValueError, match="immutable after canonical materialization"):
        configurations.update_portfolio_configuration(
            "cccccccc-cccc-cccc-cccc-cccccccccccc",
            valuation_quote_asset_uid="dddddddd-dddd-dddd-dddd-dddddddddddd",
        )


def test_job_launchers_have_no_business_arguments() -> None:
    import inspect

    from src.jobs.run_binance_market_cap_portfolio import main as portfolio_main
    from src.jobs.run_binance_market_cap_signal import main as signal_main

    assert not inspect.signature(signal_main).parameters
    assert not inspect.signature(portfolio_main).parameters


def test_referenced_signal_delete_checks_before_touching_job(monkeypatch) -> None:
    from src.operations import portfolio_jobs

    configuration = SimpleNamespace(
        uid="11111111-1111-1111-1111-111111111111",
        job_uid="22222222-2222-2222-2222-222222222222",
    )
    touched_job = False

    def fail_dependency_check(_configuration):
        raise ValueError("referenced")

    def touch_job(*_args, **_kwargs):
        nonlocal touched_job
        touched_job = True

    monkeypatch.setattr(portfolio_jobs, "get_signal_configuration", lambda _uid: configuration)
    monkeypatch.setattr(
        portfolio_jobs, "assert_signal_configuration_deletable", fail_dependency_check
    )
    monkeypatch.setattr(portfolio_jobs, "_job", touch_job)

    with pytest.raises(ValueError, match="referenced"):
        portfolio_jobs.delete_signal_job(configuration.uid)

    assert not touched_job


def test_job_run_resolution_uses_job_run_uid_then_job_uid(monkeypatch) -> None:
    from src.operations import portfolio_jobs

    run = SimpleNamespace(
        uid="11111111-1111-1111-1111-111111111111",
        job_uid="22222222-2222-2222-2222-222222222222",
        organization_environment_uid=None,
    )
    configuration = SimpleNamespace(uid="33333333-3333-3333-3333-333333333333")

    class FakeJobRun:
        @classmethod
        def filter(cls, **kwargs):
            assert kwargs["uid"] == run.uid
            return [run]

    monkeypatch.setattr("mainsequence.client.JobRun", FakeJobRun)
    monkeypatch.setattr(
        portfolio_jobs,
        "get_signal_configuration_by_job_uid",
        lambda job_uid: configuration if str(job_uid) == run.job_uid else None,
    )

    resolved, resolved_run = portfolio_jobs._resolve_current_configuration(
        kind="signal", job_run_uid=run.uid
    )

    assert resolved is configuration
    assert resolved_run is run
