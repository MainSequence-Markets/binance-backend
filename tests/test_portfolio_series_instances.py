"""This connector's private portfolio series (docs/adr/0024).

The signal weights, the rebalance state, the calendar events, the event ledger and the
interpolated prices are tables of this connector, declared on ms-markets' series contracts and
written by its nodes. Markets' own series are published to, never written.
"""

from __future__ import annotations

import importlib
import inspect
import uuid
from types import SimpleNamespace

import pytest

SERIES_TABLES = {
    "SignalWeightsTS": "binance_connectors__signalweightsts__main",
    "PortfolioRebalanceStateTS": "binance_connectors__portfoliorebalancestatets__engine",
    "PortfolioCalendarEventsTS": "binance_connectors__portfoliocalendareventsts__engine",
    "PortfolioEventLedgerTS": "binance_connectors__portfolioeventledgerts__engine",
    "InterpolatedPricesTS": "binance_connectors__interpolatedpricests__cbfe79d41bcedb52",
}
# Tables revision 0023 replaces: the engine before ms-markets 4 wrote them.
REPLACED_TABLES = {
    "binance_connectors__portfoliosts__main",
    "binance_connectors__portfolioweightsts__main",
    "binance_connectors__portfoliorebalancestatets__main",
    "binance_connectors__portfoliocalendareventsts__main",
    "binance_connectors__portfolioeventledgerts__main",
    "binance_connectors__interpolated_prices__t_66cf0aee4febe30f",
    "binance_connectors__portfolio_mark_1d",
}


def _signal_configuration(*, derived: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        uid=uuid.UUID(int=1),
        name="Top 10",
        universe_uid=uuid.UUID(int=2),
        derived_universe_uid=uuid.UUID(int=3) if derived else None,
        weighting_method="market_cap",
        maximum_forward_fill_seconds=172_800,
    )


def _portfolio_configuration() -> SimpleNamespace:
    return SimpleNamespace(
        uid=uuid.UUID(int=10),
        name="Top 10 portfolio",
        signal_configuration_uid=uuid.UUID(int=1),
        valuation_quote_asset_uid=uuid.UUID(int=4),
        exposure_type="usdm_perpetual",
        portfolio_uid=uuid.UUID(int=11),
    )


@pytest.fixture
def unbound_output_tables(monkeypatch):
    """Build updaters offline: binding an output table is a MetaTables catalog lookup."""

    import metatables.updaters.updaters as updaters_module

    monkeypatch.setattr(
        updaters_module, "ensure_registered_output_table", lambda table, context: table
    )


def test_the_series_tables_live_in_the_connector_namespace_and_its_provider() -> None:
    from src.migrations.registry import metatable_provider_models
    from src.migrations.scopes import resolve_scope
    from src.portfolios.series_instances import provider_series_models

    models = provider_series_models()
    assert {
        model.__metatable_identifier__.split(".")[1]: model.__table__.name for model in models
    } == SERIES_TABLES
    assert {model.__metatable_namespace__ for model in models} == {"binance-connectors"}
    assert set(models) <= set(metatable_provider_models())
    assert resolve_scope(["portfolio-series"]) == models


def test_revision_0023_replaces_the_tables_of_the_earlier_engine() -> None:
    from src.portfolios.marks import BinancePortfolioMarkStorage
    from src.portfolios.series_instances import (
        BinanceSignalWeightsStorage,
        provider_series_models,
    )

    revision = importlib.import_module(
        "src.migrations.versions.binance_connectors.0023_adr_0024_published_portfolio_series"
    )
    assert (revision.revision, revision.down_revision) == ("0023", "0022")
    upgrade = inspect.getsource(revision.upgrade)
    signals = BinanceSignalWeightsStorage.__table__.name
    created = {model.__table__.name for model in provider_series_models()} - {signals}
    created.add(BinancePortfolioMarkStorage.__table__.name)

    assert upgrade.count("op.create_table(") == len(created)
    for name in created:
        assert f'op.create_table(\n        "{name}"' in upgrade
    assert upgrade.count("op.drop_table(") == len(REPLACED_TABLES)
    for name in REPLACED_TABLES:
        assert f'op.drop_table("{name}")' in upgrade
    # The signal Jobs' observations are inputs nothing can compute again: the table stays.
    assert signals not in upgrade


def test_every_signal_writes_the_connector_table_under_its_known_identity(
    unbound_output_tables,
) -> None:
    from src.portfolios.exposure_signal import build_portfolio_exposure_signal
    from src.portfolios.series_instances import BinanceSignalWeightsStorage
    from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

    signals = [
        build_universe_market_cap_signal(_signal_configuration()),
        build_universe_market_cap_signal(_signal_configuration(derived=True)),
        build_portfolio_exposure_signal(
            _portfolio_configuration(),
            source_signal_uid="source-signal",
            maximum_forward_fill_seconds=3_600,
        ),
    ]
    assert {signal.output_table for signal in signals} == {BinanceSignalWeightsStorage}
    # Stored observations are read by signal uid: another uid would leave them behind.
    assert [signal.signal_uid for signal in signals] == [
        "5c3ff76159abd722f18d09514ec2a509",
        "6fa6ad87e0ee726cb5b8ad9ae14949db",
        "142edbb11a33974a761d0a67e732ffee",
    ]


def test_a_signal_in_a_portfolio_run_only_reads_what_its_job_wrote(
    unbound_output_tables, monkeypatch
) -> None:
    from src.portfolios.universe_market_cap_signal import (
        BinanceUniverseMarketCapSignal,
        build_universe_market_cap_signal,
    )

    monkeypatch.setattr(
        BinanceUniverseMarketCapSignal,
        "_compute_observation",
        lambda self: pytest.fail("a portfolio run computed the signal"),
    )
    signal = build_universe_market_cap_signal(_signal_configuration())
    identity = signal.signal_uid
    read = signal.read_in_portfolio(["ETH__BINANCE", "BTC__BINANCE", "ETH__BINANCE"])

    assert read.get_asset_list() == ["BTC__BINANCE", "ETH__BINANCE"]
    assert read._calculate_signal_weights().empty
    assert read.signal_uid == identity
    with pytest.raises(ValueError, match="at least one Asset"):
        signal.read_in_portfolio([])


def test_stored_observations_are_read_from_the_table_itself(monkeypatch) -> None:
    # A reader has no update record: on a database no signal has run in, reading through an
    # updater fails instead of finding no rows.
    from metatables import TimeIndexTableRef
    from src.assets import msm_runtime
    from src.portfolios import signal_history
    from src.portfolios.series_instances import BinanceSignalWeightsStorage

    monkeypatch.setattr(msm_runtime, "create_portfolio_markets_runtime", lambda: None)
    monkeypatch.setattr(
        BinanceSignalWeightsStorage,
        "get_time_index_meta_table",
        classmethod(lambda cls: SimpleNamespace(uid="signal-table")),
    )
    monkeypatch.setattr(TimeIndexTableRef, "from_uid", classmethod(lambda cls, uid: ("ref", uid)))

    assert signal_history._signal_reader() == ("ref", "signal-table")


def test_a_bars_table_without_interpolated_prices_is_refused() -> None:
    from src.data_nodes.binance_bars_storage import trade_time_bars_storage
    from src.portfolios.series_instances import (
        BinanceInterpolatedPrices1dStorage,
        interpolated_prices_storage,
    )

    daily = trade_time_bars_storage("1d").__table__.name
    assert interpolated_prices_storage(daily) is BinanceInterpolatedPrices1dStorage
    with pytest.raises(ValueError, match=daily):
        interpolated_prices_storage("binance_connectors__barstrd_1h")


def test_configurations_record_no_series_placement() -> None:
    from src.portfolios import configurations

    for model in (
        configurations.BinanceMarketCapSignalConfigurationTable,
        configurations.BinanceMarketCapPortfolioConfigurationTable,
    ):
        assert not any("storage" in column.name for column in model.__table__.columns)
    for row_type in (
        configurations.BinanceMarketCapSignalConfiguration,
        configurations.BinanceMarketCapPortfolioConfiguration,
    ):
        assert not any("storage" in name for name in row_type.model_fields)
    assert not [name for name in dir(configurations) if name.startswith("set_series")]


def test_revision_0021_drops_the_unused_0003_table_and_downgrade_restores_it() -> None:
    import sqlalchemy as sa
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    created = importlib.import_module(
        "src.migrations.versions.binance_connectors.0003_full_account_portfolio_interpolated_"
    )
    revision = importlib.import_module(
        "src.migrations.versions.binance_connectors.0021_drop_unused_markets_interpolated_prices"
    )
    assert (revision.revision, revision.down_revision) == ("0021", "0020")

    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        context = MigrationContext.configure(connection)

        def shape() -> dict[str, object]:
            inspector = sa.inspect(connection)
            if revision.TABLE not in inspector.get_table_names():
                return {}
            return {
                "columns": [
                    (column["name"], str(column["type"]), column["nullable"])
                    for column in inspector.get_columns(revision.TABLE)
                ],
                "indexes": sorted(
                    (index["name"], tuple(index["column_names"]), bool(index["unique"]))
                    for index in inspector.get_indexes(revision.TABLE)
                ),
                "foreign_keys": [
                    (fk["constrained_columns"], fk["referred_table"], fk["referred_columns"])
                    for fk in inspector.get_foreign_keys(revision.TABLE)
                ],
            }

        with Operations.context(context):
            created.upgrade()
            from_0003 = shape()
            revision.upgrade()
            dropped = shape()
            revision.downgrade()
            restored = shape()

    assert from_0003["columns"] and dropped == {}
    assert restored == from_0003
    # Only 0003's table is dropped: 0005's is still written by the deployed release.
    assert inspect.getsource(revision.upgrade).count("op.drop_table(") == 1
