"""An account's portfolios share one price chain (ADR 0033).

``AccountInstrumentBars`` is configured by the account and the bars profile and resolves its assets when
it runs; the account's ``InterpolatedPrices`` take their assets from it (ms-markets 6.2.1). Every
portfolio of the account on that profile is valued by that one chain, and every node of the graph
rebuilds in a node Job run. Nothing here leaves the process.
"""

from __future__ import annotations

import datetime as dt
import socket
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest
from conftest import bound_tables

import metatables.updaters.job_mode as job_mode
from binance_connectors.market_data.account_bars import (
    AccountInstrumentBars,
    AccountInstrumentBarsConfig,
)
from binance_connectors.market_data.binance_bars import BinanceInstrumentBarsFetch
from binance_connectors.market_data.storage import storage_for
from binance_connectors.portfolios import bars_scope, execution
from binance_connectors.portfolios.execution import ResolvedPortfolioConfiguration
from metatables import TimeIndexTableUpdater

ACCOUNT_UID = uuid.UUID("66666666-6666-4666-8666-666666666666")
OTHER_ACCOUNT_UID = uuid.UUID("88888888-8888-4888-8888-888888888888")
PROFILE = ("1d", "spot", "raw")
START = dt.datetime(2026, 11, 16, 14, tzinfo=dt.UTC)
AAPL = f"BINANCE::{uuid.UUID(int=1)}"
NVDA = f"BINANCE::{uuid.UUID(int=3)}"
SCOPE = "binance_connectors.portfolios.bars_scope.resolve_account_bars_scope"
CURRENT = "binance_connectors.market_data.services.daily_bars_current_through"


def _bars(account_uid=ACCOUNT_UID, profile=PROFILE) -> AccountInstrumentBars:
    frequency_id, feed, adjustment = profile
    return AccountInstrumentBars(
        AccountInstrumentBarsConfig(
            account_uid=account_uid, frequency_id=frequency_id, feed=feed, adjustment=adjustment
        )
    )


def _scope(*assets: str) -> bars_scope.AccountBarsScope:
    return bars_scope.AccountBarsScope(
        account_uid=str(ACCOUNT_UID),
        profile=PROFILE,
        configuration_uids=("configuration",),
        retired_configuration_uids=(),
        signal_uids=("signal",) if assets else (),
        asset_identifiers=assets,
    )


@pytest.fixture
def offline(monkeypatch):
    """Refuse every connection: building, checking and rebuilding make no request."""

    def refuse(*_args, **_kwargs):
        raise AssertionError("A node's build, check or rebuild made a request.")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def _price_tables():
    from binance_connectors.instances import INTERPOLATED_PRICES_BY_PROFILE

    return storage_for(*PROFILE), INTERPOLATED_PRICES_BY_PROFILE[PROFILE]


# ------------------------------------------------------------------------------------------------
# No asset enters an update hash (decision 1)
# ------------------------------------------------------------------------------------------------
def test_the_accounts_bars_hash_their_account_and_profile_only(bound_bars_tables) -> None:
    bars = _bars()

    # Only the configuration is saved: no client, no list of assets.
    assert set(bars.build_configuration) == {
        "config",
        "hash_namespace",
        "table_updater_class_import_path",
    }
    assert bars.config.asset_list is None
    assert bars.output_table is storage_for(*PROFILE)
    assert bars.update_hash == _bars(profile=("1d", "SPOT", "raw")).update_hash
    assert bars.update_hash != _bars(account_uid=OTHER_ACCOUNT_UID).update_hash
    with pytest.raises(ValueError):
        _bars(profile=("1d", "usdm", "raw"))


def test_the_accounts_prices_take_their_assets_from_its_bars(offline) -> None:
    from binance_connectors.portfolios.interpolated_prices import build_account_interpolated_prices

    with bound_tables(*_price_tables()):
        prices = build_account_interpolated_prices(account_uid=ACCOUNT_UID, profile=PROFILE)
        again = build_account_interpolated_prices(account_uid=ACCOUNT_UID, profile=PROFILE)
        other = build_account_interpolated_prices(account_uid=OTHER_ACCOUNT_UID, profile=PROFILE)

        assert prices.interpolation_config.asset_list is None
        assert isinstance(prices.bars_ts, AccountInstrumentBars)
        assert prices.dependencies() == {"bars_ts": prices.bars_ts}
        assert prices.update_hash == again.update_hash != other.update_hash
        # The assets are resolved when it runs, from its source, and kept on the source.
        with patch(SCOPE, return_value=_scope(AAPL, NVDA)) as resolve:
            assert prices.get_asset_list() == [AAPL, NVDA]
            assert prices.bars_ts.get_asset_list() == [AAPL, NVDA]
        resolve.assert_called_once_with(ACCOUNT_UID, PROFILE)


# ------------------------------------------------------------------------------------------------
# AccountInstrumentBars resolves everything when it runs (decision 2)
# ------------------------------------------------------------------------------------------------
def test_the_bars_fetch_nothing_when_there_is_nothing_to_fetch(bound_bars_tables) -> None:
    close = dt.datetime(2026, 11, 20, 21, tzinfo=dt.UTC)

    # Every asset already holds its last final bar: no keys, no Binance request.
    bars = _bars()
    with (
        patch(SCOPE, return_value=_scope(AAPL, NVDA)),
        patch(CURRENT, return_value=close) as current,
        patch.object(AccountInstrumentBars, "_connect") as connect,
        patch.object(BinanceInstrumentBarsFetch, "update") as fetch,
    ):
        assert bars.update().empty
    current.assert_called_once_with(PROFILE, [AAPL, NVDA])
    connect.assert_not_called()
    fetch.assert_not_called()

    # An account with no live portfolio on the profile: not even the check.
    bars = _bars()
    with (
        patch(SCOPE, return_value=_scope()),
        patch(CURRENT) as current,
        patch.object(AccountInstrumentBars, "_connect") as connect,
    ):
        assert bars.update().empty
    current.assert_not_called()
    connect.assert_not_called()


def test_the_bars_fetch_with_the_accounts_keys_and_a_failure_is_the_nodes(
    bound_bars_tables,
) -> None:
    frame = pd.DataFrame({"close": [1.0]})
    bars = _bars()
    with (
        patch(SCOPE, return_value=_scope(AAPL)),
        patch(CURRENT, return_value=None),
        patch.object(AccountInstrumentBars, "_connect") as connect,
        patch.object(BinanceInstrumentBarsFetch, "update", return_value=frame) as fetch,
    ):
        assert bars.update() is frame
    connect.assert_called_once_with()
    fetch.assert_called_once_with()

    # A failed fetch is the node's failure: it blocks what needs the bars (ADR 0033).
    bars = _bars()
    with (
        patch(SCOPE, return_value=_scope(AAPL)),
        patch(CURRENT, return_value=None),
        patch.object(AccountInstrumentBars, "_connect"),
        patch.object(
            BinanceInstrumentBarsFetch, "update", side_effect=RuntimeError("Binance is down")
        ),
        pytest.raises(RuntimeError, match="Binance is down"),
    ):
        bars.update()


def test_bars_reconnect_without_credentials(bound_bars_tables):
    bars = _bars()
    with patch("binance_connectors.account.credentials.load_account_credentials") as load:
        bars._connect()
    assert bars._historical_client is not None
    load.assert_not_called()


# ------------------------------------------------------------------------------------------------
# A portfolio's run uses its account's chain (decision 4)
# ------------------------------------------------------------------------------------------------
def _resolved(name: str, *, account_uid=ACCOUNT_UID, feed_account=None, profile=PROFILE):
    frequency_id, feed, adjustment = profile
    return ResolvedPortfolioConfiguration(
        configuration=SimpleNamespace(
            uid=uuid.UUID(name * 32),
            account_uid=account_uid,
            upsample_frequency_id="1d",
            intraday_bar_interpolation_rule="ffill",
        ),
        bars_configuration=SimpleNamespace(
            uid=f"bars-{name}",
            account_uid=feed_account,
            frequency_id=frequency_id,
            feed=feed,
            adjustment=adjustment,
        ),
        rebalance_configuration=SimpleNamespace(),
        signal_uid=f"signal-{name}",
        signal_start_time=START,
        asset_identifiers=(),
        source_time_index_meta_table_uid="bars-table",
    )


def test_a_run_builds_one_chain_per_account_and_profile() -> None:
    built = []

    def build(**kwargs):
        built.append(kwargs)
        return object()

    chains: dict = {}
    with patch.object(execution, "build_account_interpolated_prices", build):
        own = execution.account_price_chain(_resolved("a"), chains)
        # A portfolio not yet adopted, priced by a feed of the same account.
        named = execution.account_price_chain(
            _resolved("b", account_uid=None, feed_account=ACCOUNT_UID), chains
        )
        other_profile = execution.account_price_chain(
            _resolved("c", profile=("1d", "usdm", "raw")), chains
        )
        other_account = execution.account_price_chain(
            _resolved("d", account_uid=OTHER_ACCOUNT_UID), chains
        )
        # A run of one configuration builds its own, the same way.
        alone = execution.account_price_chain(_resolved("e"))

    assert own is named
    assert len({id(own), id(other_profile), id(other_account), id(alone)}) == 4
    assert [(call["account_uid"], call["profile"]) for call in built] == [
        (str(ACCOUNT_UID), PROFILE),
        (str(ACCOUNT_UID), ("1d", "usdm", "raw")),
        (str(OTHER_ACCOUNT_UID), PROFILE),
        (str(ACCOUNT_UID), PROFILE),
    ]
    with pytest.raises(LookupError, match="without an account"):
        execution.account_price_chain(_resolved("f", account_uid=None))


# ------------------------------------------------------------------------------------------------
# Every updater rebuilds in a node Job run (decision 6)
# ------------------------------------------------------------------------------------------------
def _plan(resolved, chains):
    from binance_connectors.portfolios.signal_definitions import signal_uid_for_key

    with (
        patch.object(
            execution,
            "ensure_trading_calendar",
            return_value=SimpleNamespace(uid="calendar-uid", unique_identifier="CRYPTO_24_7"),
        ),
        patch(
            "binance_connectors.portfolios.provided_weights.portfolio_signal_key",
            return_value=f"key-{resolved.signal_uid}",
        ),
    ):
        resolved = ResolvedPortfolioConfiguration(
            **{
                **{name: getattr(resolved, name) for name in resolved.__slots__},
                "signal_uid": signal_uid_for_key(f"key-{resolved.signal_uid}"),
            }
        )
        return execution.build_portfolio_run(resolved, price_chains=chains)


def _ledger(plan, portfolio: str):
    from msm_portfolios.time_index import PortfolioValues

    from binance_connectors.instances import (
        BinancePortfolioEventLedgerStorage,
        BinancePortfolioRebalanceStateStorage,
    )

    values = PortfolioValues(
        portfolio_configuration=plan.portfolio_configuration,
        rebalance_output_table=BinancePortfolioRebalanceStateStorage,
        event_ledger_output_table=BinancePortfolioEventLedgerStorage,
    )
    values.portfolio_weights.set_portfolio_configuration(
        plan.portfolio_configuration, portfolio_identifier=portfolio
    )
    return values.portfolio_weights.ensure_portfolio_engine()


def _nodes(*heads: TimeIndexTableUpdater) -> list[TimeIndexTableUpdater]:
    """Every updater of the heads' joined graph, as MetaTables plans it: by update hash."""
    found: dict[str, TimeIndexTableUpdater] = {}
    pending = list(heads)
    while pending:
        node = pending.pop()
        if node.update_hash in found:
            continue
        found[node.update_hash] = node
        pending.extend(
            dependency
            for dependency in node.dependencies().values()
            if isinstance(dependency, TimeIndexTableUpdater)
        )
    return list(found.values())


def _records(monkeypatch, nodes: list[TimeIndexTableUpdater]) -> None:
    """MetaTables' update records of ``nodes``, as a run registers and saves them."""

    def record(node: TimeIndexTableUpdater) -> SimpleNamespace:
        return SimpleNamespace(
            uid=f"update-{node.update_hash}",
            update_hash=node.update_hash,
            build_configuration=dict(node.local_initial_configuration),
            output_table=node.output_table_uid,
        )

    class Records:
        @staticmethod
        def get(uid: str) -> SimpleNamespace:
            return next(record(node) for node in nodes if f"update-{node.update_hash}" == uid)

        @staticmethod
        def filter(update_hash: str, output_table__uid: str) -> list[SimpleNamespace]:
            return [
                record(node)
                for node in nodes
                if node.update_hash == update_hash and node.output_table_uid == output_table__uid
            ]

    monkeypatch.setattr(job_mode, "TimeIndexTableUpdate", Records)


def test_two_portfolios_of_an_account_make_seven_nodes_and_each_rebuilds(
    offline, monkeypatch
) -> None:
    from binance_connectors.instances import (
        BinancePortfolioCalendarEventsStorage,
        BinancePortfolioEventLedgerStorage,
        BinancePortfolioRebalanceStateStorage,
    )
    from binance_connectors.portfolios.configurations import BinancePortfolioConfiguration

    def configuration(name: str) -> BinancePortfolioConfiguration:
        return BinancePortfolioConfiguration.model_validate(
            {
                "uid": uuid.UUID(name * 32),
                "name": f"Portfolio {name}",
                "description": None,
                "owner_gateway_uid": "owner",
                "owner_user_uid": "owner",
                "account_uid": ACCOUNT_UID,
                "signal_definition_uid": uuid.UUID(int=7),
                "bars_configuration_uid": None,
                "rebalance_configuration_uid": uuid.UUID(int=4),
                "portfolio_uid": None,
                "scheduled": True,
                "upsample_frequency_id": "1d",
                "intraday_bar_interpolation_rule": "ffill",
                "valuation_column": "close",
                "valuation_maximum_staleness_seconds": 86_400,
                "fail_on_missing_prices": True,
                "commission_fee": 0.00018,
                "created_at": START,
                "updated_at": START,
            }
        )

    rebalance = SimpleNamespace(
        uid=uuid.UUID(int=4),
        strategy="immediate_signal",
        calendar_identifier="CRYPTO_24_7",
        session_label="regular",
    )
    with bound_tables(
        *_price_tables(),
        BinancePortfolioCalendarEventsStorage,
        BinancePortfolioRebalanceStateStorage,
        BinancePortfolioEventLedgerStorage,
    ):
        chains: dict = {}
        heads = []
        for name in "ab":
            resolved = ResolvedPortfolioConfiguration(
                configuration=configuration(name),
                bars_configuration=SimpleNamespace(
                    uid=f"bars-{name}",
                    account_uid=None,
                    frequency_id="1d",
                    feed="spot",
                    adjustment="raw",
                ),
                rebalance_configuration=rebalance,
                signal_uid=f"signal-{name}",
                signal_start_time=START,
                asset_identifiers=(),
                source_time_index_meta_table_uid="bars-table",
            )
            heads.append(_ledger(_plan(resolved, chains), f"BINANCE_PORTFOLIO__{name}"))
        nodes = _nodes(*heads)
        _records(monkeypatch, nodes)

        kinds = sorted(type(node).__name__ for node in nodes)
        # 2N + 3: the account's bars, its prices and the calendar's events once, then each
        # portfolio's rebalance and ledger.
        assert kinds == [
            "AccountInstrumentBars",
            "InterpolatedPrices",
            "PortfolioCalendarEvents",
            "PortfolioEngine",
            "PortfolioEngine",
            "PortfolioRebalance",
            "PortfolioRebalance",
        ]
        for node in nodes:
            arguments = job_mode.node_arguments(node)
            rebuilt = job_mode.rebuild_updater(
                f"update-{node.update_hash}",
                arguments["output_table"],
                arguments["argument_tables"],
            )
            assert type(rebuilt) is type(node)
            assert rebuilt.update_hash == node.update_hash
            assert rebuilt.output_table is node.output_table
