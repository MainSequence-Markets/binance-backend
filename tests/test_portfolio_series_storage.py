"""The connector's portfolio time series live in its own namespace (ms-markets ADR 0047).

Six contract instances (values, weights, signal weights, rebalance state, calendar events, event
ledger) and the InterpolatedPrices table belong to ``binance-connectors``; each configuration's
``series_storage`` says whether its history has moved there; the move copies rows, flips the
configuration and only then registers the Markets catalog row.
"""

from __future__ import annotations

import importlib
import inspect
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

INSTANCE_TABLES = {
    "PortfoliosTS": "binance_connectors__portfoliosts__main",
    "PortfolioWeightsTS": "binance_connectors__portfolioweightsts__main",
    "SignalWeightsTS": "binance_connectors__signalweightsts__main",
    "PortfolioRebalanceStateTS": "binance_connectors__portfoliorebalancestatets__main",
    "PortfolioCalendarEventsTS": "binance_connectors__portfoliocalendareventsts__main",
    "PortfolioEventLedgerTS": "binance_connectors__portfolioeventledgerts__main",
}


def _signal_configuration(storage: str, *, derived: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        uid=uuid.UUID(int=1),
        name="Top 10",
        universe_uid=uuid.UUID(int=2),
        derived_universe_uid=uuid.UUID(int=3) if derived else None,
        weighting_method="market_cap",
        maximum_forward_fill_seconds=172_800,
        series_storage=storage,
    )


def _portfolio_configuration(storage: str, *, exposure_type: str = "spot_currency") -> SimpleNamespace:
    return SimpleNamespace(
        uid=uuid.UUID(int=10),
        name="Top 10 portfolio",
        signal_configuration_uid=uuid.UUID(int=1),
        valuation_quote_asset_uid=uuid.UUID(int=4),
        exposure_type=exposure_type,
        portfolio_uid=uuid.UUID(int=11),
        series_storage=storage,
    )


@pytest.fixture
def unbound_output_tables(monkeypatch):
    """Build updaters offline: binding an output table is a MetaTables catalog lookup."""

    import metatables.updaters.updaters as updaters_module

    monkeypatch.setattr(
        updaters_module, "ensure_registered_output_table", lambda table, context: table
    )


def test_instances_live_in_the_connector_namespace_and_its_migration_provider() -> None:
    from src.migrations.registry import metatable_provider_models
    from src.migrations.scopes import resolve_scope
    from src.portfolios.series_storage import provider_series_models

    instances = provider_series_models()
    assert {
        model.__metatable_identifier__.split(".")[1]: model.__table__.name for model in instances
    } == INSTANCE_TABLES
    assert {model.__table__.info["namespace"] for model in instances} == {"binance-connectors"}
    assert set(instances) <= set(metatable_provider_models())
    assert resolve_scope(["portfolio-series"]) == instances


def test_revision_0019_creates_every_instance_and_the_series_storage_column() -> None:
    from src.portfolios.configurations import (
        BinanceMarketCapPortfolioConfigurationTable,
        BinanceMarketCapSignalConfigurationTable,
    )
    from src.portfolios.series_storage import provider_series_models

    revision = importlib.import_module(
        "src.migrations.versions.binance_connectors.0019_adr_0047_portfolio_series_instances"
    )
    assert (revision.revision, revision.down_revision) == ("0019", "0018")
    source = inspect.getsource(revision.upgrade)
    for model in provider_series_models():
        assert f"op.create_table('{model.__table__.name}'" in source
        for index in model.__table__.indexes:
            assert index.name in source
        assert model.__metatable_identifier__ in source
    assert revision.CONFIGURATION_TABLES == (
        BinanceMarketCapSignalConfigurationTable.__table__.name,
        BinanceMarketCapPortfolioConfigurationTable.__table__.name,
    )
    assert 'server_default="markets"' in source


def test_revision_0020_moves_the_0005_interpolated_prices_table_to_the_connector() -> None:
    import msm_portfolios.time_index.prices.storage as storage_module

    from src.portfolios.interpolated_prices_schema import (
        configured_binance_interpolated_prices_storage,
    )

    revision = importlib.import_module(
        "src.migrations.versions.binance_connectors."
        "0020_adr_0047_binance_interpolated_prices_66cf0aee4febe30f"
    )
    with patch.object(
        storage_module,
        "_interpolated_prices_storage_identity_suffix",
        return_value="66cf0aee4febe30f",
    ):
        storage = configured_binance_interpolated_prices_storage(
            source_time_index_meta_table_uid="revision-0020-test", source_cadence="1d"
        )
    source = inspect.getsource(revision.upgrade)
    assert storage.__table__.name == "binance_connectors__interpolated_prices__t_66cf0aee4febe30f"
    assert f'"{storage.__table__.name}"' in source
    assert storage.__table__.info["identifier"] in source
    assert '"namespace": "binance-connectors"' in source
    assert (revision.revision, revision.down_revision) == ("0020", "0019")


def test_signals_write_the_table_their_configuration_names_with_the_same_identity(
    unbound_output_tables,
) -> None:
    from msm_portfolios.time_index.signals.storage import SignalWeightsStorage

    from src.portfolios.series_storage import provider_signal_weights_storage
    from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

    core = build_universe_market_cap_signal(_signal_configuration("markets"))
    provider = build_universe_market_cap_signal(_signal_configuration("provider"))

    assert core.output_table is SignalWeightsStorage
    assert provider.output_table is provider_signal_weights_storage()
    # The output table does not enter the update hash: the signal keeps its uid and record key.
    assert (provider.signal_uid, provider.update_hash) == (core.signal_uid, core.update_hash)


def test_the_usdm_exposure_signal_follows_its_portfolio(unbound_output_tables) -> None:
    from msm_portfolios.time_index.signals.storage import SignalWeightsStorage

    from src.portfolios.exposure_signal import build_portfolio_exposure_signal
    from src.portfolios.series_storage import provider_signal_weights_storage

    signals = {
        storage: build_portfolio_exposure_signal(
            _portfolio_configuration(storage, exposure_type="usdm_perpetual"),
            source_signal_uid="source-signal",
            maximum_forward_fill_seconds=3_600,
        )
        for storage in ("markets", "provider")
    }

    assert signals["markets"].output_table is SignalWeightsStorage
    assert signals["provider"].output_table is provider_signal_weights_storage()
    assert signals["markets"].signal_uid == signals["provider"].signal_uid


def test_portfolio_tables_exist_only_for_provider_configurations() -> None:
    from src.portfolios.execution import _output_table
    from src.portfolios.series_storage import (
        portfolio_series_tables,
        provider_portfolio_event_ledger_storage,
    )

    assert portfolio_series_tables(_portfolio_configuration("markets")) is None
    assert _output_table(None, "event_ledger") == {}
    tables = portfolio_series_tables(_portfolio_configuration("provider"))
    assert {
        name: getattr(tables, name).__table__.name
        for name in (
            "values",
            "weights",
            "signal_weights",
            "rebalance_state",
            "calendar_events",
            "event_ledger",
        )
    } == {
        "values": INSTANCE_TABLES["PortfoliosTS"],
        "weights": INSTANCE_TABLES["PortfolioWeightsTS"],
        "signal_weights": INSTANCE_TABLES["SignalWeightsTS"],
        "rebalance_state": INSTANCE_TABLES["PortfolioRebalanceStateTS"],
        "calendar_events": INSTANCE_TABLES["PortfolioCalendarEventsTS"],
        "event_ledger": INSTANCE_TABLES["PortfolioEventLedgerTS"],
    }
    assert _output_table(tables, "event_ledger") == {
        "output_table": provider_portfolio_event_ledger_storage()
    }


@pytest.mark.parametrize(
    ("exposure_type", "signal_storage", "derived", "expected"),
    [
        ("spot_currency", "provider", False, ("values", "weights", "signal")),
        ("spot_currency", "markets", False, ("values", "weights", None)),
        ("usdm_perpetual", "markets", False, ("values", None, "signal")),
        ("usdm_perpetual", "markets", True, ("values", None, None)),
    ],
)
def test_catalog_registration_names_the_instances_that_hold_the_portfolio(
    monkeypatch, exposure_type, signal_storage, derived, expected
) -> None:
    from msm_portfolios.api.datasets import PortfolioDatasets

    from src.portfolios import series_storage

    uids = {
        INSTANCE_TABLES["PortfoliosTS"]: "values",
        INSTANCE_TABLES["PortfolioWeightsTS"]: "weights",
        INSTANCE_TABLES["SignalWeightsTS"]: "signal",
    }
    monkeypatch.setattr(
        series_storage,
        "registered_time_index_meta_table",
        lambda storage: SimpleNamespace(uid=uids[storage.__table__.name]),
    )
    registered: list[tuple[dict[str, Any], bool]] = []
    monkeypatch.setattr(
        PortfolioDatasets,
        "register",
        classmethod(lambda cls, registration, reconcile=True: registered.append((registration, reconcile)) or "state"),
    )
    configuration = _portfolio_configuration("provider", exposure_type=exposure_type)

    state = series_storage.register_portfolio_series(
        configuration,
        _signal_configuration(signal_storage, derived=derived),
        portfolio_uid=configuration.portfolio_uid,
    )

    assert state == "state"
    assert registered == [
        (
            {
                "portfolio_uid": str(configuration.portfolio_uid),
                "values_meta_table_uid": expected[0],
                "weights_meta_table_uid": expected[1],
                "signal_meta_table_uid": expected[2],
            },
            True,
        )
    ]
    assert (
        series_storage.register_portfolio_series(
            _portfolio_configuration("markets"),
            _signal_configuration("provider"),
            portfolio_uid=configuration.portfolio_uid,
        )
        is None
    )


def test_interpolation_uses_the_connector_table_once_registered(monkeypatch) -> None:
    from src.portfolios import interpolated_prices_schema as schema

    registered: set[str] = set()
    monkeypatch.setattr(
        schema,
        "find_time_index_meta_table_by_physical_name",
        lambda name: SimpleNamespace(uid=name) if name in registered else None,
    )
    arguments = {"source_time_index_meta_table_uid": "bars-uid", "source_cadence": "1d"}
    provider = schema.configured_binance_interpolated_prices_storage(**arguments)
    markets = schema.markets_binance_interpolated_prices_storage(**arguments)
    assert provider.__table__.name.startswith("binance_connectors__interpolated_prices__")
    assert markets.__table__.name.startswith("ms_markets__interpolated_prices__")
    assert provider.__table__.name.rsplit("__", 1)[1] == markets.__table__.name.rsplit("__", 1)[1]

    assert schema.resolve_interpolated_prices_storage(**arguments) == (provider, None, True)
    registered.add(markets.__table__.name)
    storage, meta_table, in_provider = schema.resolve_interpolated_prices_storage(**arguments)
    assert (storage, meta_table.uid, in_provider) == (markets, markets.__table__.name, False)
    registered.add(provider.__table__.name)
    storage, meta_table, in_provider = schema.resolve_interpolated_prices_storage(**arguments)
    assert (storage, in_provider) == (provider, True)


def test_new_configurations_start_on_the_connector_instances(monkeypatch) -> None:
    from src.portfolios import configurations

    created: list[dict[str, Any]] = []
    monkeypatch.setattr(configurations, "_start_runtime", lambda: None)
    monkeypatch.setattr(
        configurations, "validate_signal_references", lambda **kwargs: None
    )
    monkeypatch.setattr(
        configurations.BinanceMarketCapSignalConfiguration,
        "filter",
        classmethod(lambda cls, **kwargs: []),
    )
    monkeypatch.setattr(configurations, "ensure_signal_metadata", lambda row: "signal-uid")
    monkeypatch.setattr(
        configurations,
        "_create_row",
        lambda model, values, row_type: created.append(values) or SimpleNamespace(**values),
    )

    configurations.create_signal_configuration(name="Top 10", universe_uid=uuid.UUID(int=2))

    assert created[0]["series_storage"] == "provider"
    column = configurations.BinanceMarketCapSignalConfigurationTable.__table__.c.series_storage
    # Rows written before revision 0019, and by the release still serving, are core.
    assert column.server_default.arg == "markets"


def test_moving_a_signal_copies_then_switches(monkeypatch) -> None:
    from src.portfolios import configurations, series_cutover

    calls: list[tuple[str, Any]] = []

    def copy_key(**kwargs):
        calls.append(("copy", (kwargs["contract"], kwargs["key"], kwargs["dry_run"])))
        return series_cutover.SeriesCopyResult(
            kwargs["contract"], kwargs["dimension"], kwargs["key"], 3, 0 if kwargs["dry_run"] else 3, not kwargs["dry_run"]
        )

    monkeypatch.setattr(series_cutover, "_copy_key", copy_key)
    monkeypatch.setattr(
        configurations,
        "set_series_storage",
        lambda kind, uid, storage: calls.append(("switch", (kind, str(uid), storage))),
    )
    monkeypatch.setattr(
        "src.portfolios.universe_market_cap_signal.build_universe_market_cap_signal",
        lambda configuration: SimpleNamespace(signal_uid="signal-uid"),
    )
    configuration = _signal_configuration("markets")

    dry = series_cutover._move_signal(configuration, dry_run=True, emit=None)
    done = series_cutover._move_signal(configuration, dry_run=False, emit=None)

    assert (dry.moved, done.moved) == (False, True)
    assert calls == [
        ("copy", ("SignalWeightsTS", "signal-uid", True)),
        ("copy", ("SignalWeightsTS", "signal-uid", False)),
        ("switch", ("signal", str(configuration.uid), "provider")),
    ]


def test_an_incomplete_copy_leaves_the_portfolio_on_core_tables(monkeypatch) -> None:
    from src.portfolios import configurations, series_cutover, series_storage

    switched: list[Any] = []
    monkeypatch.setattr(
        series_cutover,
        "_copy_key",
        lambda **kwargs: series_cutover.SeriesCopyResult(
            kwargs["contract"], kwargs["dimension"], kwargs["key"], 5, 4, True
        ),
    )
    monkeypatch.setattr(configurations, "set_series_storage", lambda *args: switched.append(args))
    monkeypatch.setattr(
        series_storage, "register_portfolio_series", lambda *args, **kwargs: switched.append("catalog")
    )

    move = series_cutover._move_portfolio(
        _portfolio_configuration("markets"),
        signal_configuration=_signal_configuration("provider"),
        dry_run=False,
        emit=None,
    )

    assert move.moved is False
    assert [copy.contract for copy in move.copies] == [
        "PortfolioRebalanceStateTS",
        "PortfolioWeightsTS",
        "PortfoliosTS",
    ]
    assert switched == []


def test_moving_a_portfolio_registers_the_catalog_after_the_switch(monkeypatch) -> None:
    from src.portfolios import configurations, series_cutover, series_storage

    order: list[str] = []
    monkeypatch.setattr(
        series_cutover,
        "_copy_key",
        lambda **kwargs: order.append(f"copy {kwargs['contract']}")
        or series_cutover.SeriesCopyResult(
            kwargs["contract"], kwargs["dimension"], kwargs["key"], 2, 2, True
        ),
    )
    monkeypatch.setattr(
        configurations, "set_series_storage", lambda *args: order.append("switch")
    )
    moved = _portfolio_configuration("provider", exposure_type="usdm_perpetual")
    monkeypatch.setattr(configurations, "get_portfolio_configuration", lambda uid: moved)
    monkeypatch.setattr(
        series_storage,
        "register_portfolio_series",
        lambda configuration, signal_configuration, *, portfolio_uid: order.append(
            f"catalog {configuration.series_storage}"
        ),
    )
    monkeypatch.setattr(
        "src.portfolios.exposure_signal.build_portfolio_exposure_signal",
        lambda *args, **kwargs: SimpleNamespace(signal_uid="exposure-signal"),
    )
    monkeypatch.setattr(
        "src.portfolios.universe_market_cap_signal.build_universe_market_cap_signal",
        lambda configuration: SimpleNamespace(signal_uid="source-signal"),
    )

    move = series_cutover._move_portfolio(
        _portfolio_configuration("markets", exposure_type="usdm_perpetual"),
        signal_configuration=_signal_configuration("markets"),
        dry_run=False,
        emit=None,
    )

    assert move.moved is True
    assert order == [
        "copy PortfolioEventLedgerTS",
        "copy SignalWeightsTS",
        "switch",
        "catalog provider",
    ]


def test_a_copy_writes_through_the_instance_and_counts_both_sides(monkeypatch) -> None:
    import pandas as pd

    from src.portfolios import series_cutover, series_storage

    rows = {"core-uid": 4, "instance-uid": 0}
    runs: list[Any] = []
    monkeypatch.setattr(
        series_storage,
        "registered_time_index_meta_table",
        lambda storage: SimpleNamespace(
            uid="instance-uid" if storage.__table__.name.startswith("binance_connectors") else "core-uid"
        ),
    )
    monkeypatch.setattr(
        series_cutover,
        "read_series_rows",
        lambda table_uid, *, dimension, keys: pd.DataFrame({"x": range(rows[table_uid])}),
    )

    class FakeCopy:
        def __init__(self, config, *, output_table):
            runs.append((config, output_table))

        def run(self, *, update_tree):
            rows["instance-uid"] = rows["core-uid"]
            return False, None

    monkeypatch.setattr(series_cutover, "BinanceSeriesCopy", FakeCopy)
    from msm_portfolios.time_index.signals.storage import SignalWeightsStorage

    instance = series_storage.provider_signal_weights_storage()
    result = series_cutover._copy_key(
        contract="SignalWeightsTS",
        core_storage=SignalWeightsStorage,
        instance_storage=instance,
        dimension="signal_uid",
        key="signal-uid",
        dry_run=False,
        emit=None,
    )

    assert result.summary() == {
        "contract": "SignalWeightsTS",
        "dimension": "signal_uid",
        "key": "signal-uid",
        "source_rows": 4,
        "target_rows": 4,
        "copied": True,
        "complete": True,
    }
    (config, output_table), = runs
    assert (config.source_table_uid, config.dimension, config.keys) == (
        "core-uid",
        "signal_uid",
        ["signal-uid"],
    )
    assert output_table is instance


def test_series_cutover_report_counts_pending_moves() -> None:
    from src.portfolios.series_cutover import SeriesCutoverReport, SeriesMove

    report = SeriesCutoverReport(
        dry_run=False,
        moves=[
            SeriesMove("signal", "a", "A", moved=True),
            SeriesMove("portfolio", "b", "B", skipped_reason="a Job run is pending or running"),
        ],
    )

    summary = report.summary()
    assert (summary["moved"], summary["pending"]) == (1, 1)
    assert summary["moves"][1]["skipped_reason"] == "a Job run is pending or running"


def test_a_refused_catalog_registration_is_reported_not_raised(monkeypatch) -> None:
    from src.portfolios import execution, series_storage

    def refuse(*args, **kwargs):
        raise LookupError("PortfoliosTS instance 'x' is not a visible TimeIndexMetaTable")

    monkeypatch.setattr(series_storage, "register_portfolio_series", refuse)
    resolved = SimpleNamespace(
        configuration=_portfolio_configuration("provider"),
        signal_configuration=_signal_configuration("provider"),
    )

    state = execution.register_portfolio_series_catalog(resolved, portfolio_uid="p")

    assert state == {
        "error": "LookupError: PortfoliosTS instance 'x' is not a visible TimeIndexMetaTable"
    }
    assert execution._summarize_catalog_state(state) == {"error": state["error"]}
