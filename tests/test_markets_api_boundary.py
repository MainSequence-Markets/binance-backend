"""The connector reaches Markets registries through the Markets API (ms-markets ADR 0047).

Every runtime helper selects ms-markets' remote row backend and attaches only this connector's own
tables; the Markets adapters use set-based `msm.api` row calls and the publication composites, never
compiled SQL on a Markets table. The row classes are replaced here by recording fakes, so these
tests check what the adapters ask Markets for and how they shape the answers.
"""

from __future__ import annotations

import ast
import datetime as dt
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT = str(uuid.uuid4())
WHEN = dt.datetime(2026, 3, 5, tzinfo=dt.UTC)


def _no_runtime() -> None:
    raise RuntimeError("Markets engine is not initialized.")


@pytest.mark.parametrize(
    "helper",
    [
        "create_api_markets_runtime",
        "create_portfolio_markets_runtime",
        "create_universe_markets_runtime",
        "create_spot_markets_runtime",
        "create_futures_markets_runtime",
    ],
)
def test_runtime_helpers_select_the_markets_api_and_attach_only_own_tables(
    helper: str, monkeypatch
) -> None:
    import msm
    from msm.api.remote import active_remote_backend
    from msm.client import LazyRemoteBackend

    from src.assets import msm_runtime
    from src.settings import PROJECT_NAMESPACE

    attached: dict[str, list[Any]] = {}
    monkeypatch.setattr(
        msm, "start_engine", lambda **kwargs: attached.setdefault("models", list(kwargs["models"]))
    )
    with (
        patch("msm.bootstrap.get_runtime", side_effect=_no_runtime),
        patch(
            "msm.client.MarketsClient.from_environment",
            side_effect=AssertionError("the Markets API is found on the first row call"),
        ),
    ):
        getattr(msm_runtime, helper)()

    assert isinstance(active_remote_backend(), LazyRemoteBackend)
    assert attached["models"]
    namespaces = {model.__table__.info.get("namespace") for model in attached["models"]}
    assert namespaces == {PROJECT_NAMESPACE}


def test_account_holdings_are_published_through_the_markets_composite(monkeypatch) -> None:
    from msm.api.accounts import AccountHoldingsSet, AccountHoldingsSnapshots

    from src.account.services import publish_account_holdings

    calls: list[tuple[str, dict[str, Any]]] = []

    def publish(cls, **kwargs):
        calls.append(("publish", kwargs))
        return {"holdings_set_uid": "s1", "holdings": []}

    def upsert(cls, **kwargs):
        calls.append(("upsert", kwargs))
        return SimpleNamespace(uid="s0")

    monkeypatch.setattr(AccountHoldingsSnapshots, "publish", classmethod(publish))
    monkeypatch.setattr(AccountHoldingsSet, "upsert", classmethod(upsert))
    rows = [{"asset_identifier": "BTC__BINANCE", "quantity": 1.5, "direction": 1}]

    assert publish_account_holdings(account_uid=ACCOUNT, when=WHEN, rows=rows) == "s1"
    assert publish_account_holdings(account_uid=ACCOUNT, when=WHEN, rows=[]) == "s0"
    assert calls == [
        (
            "publish",
            {"account_uid": ACCOUNT, "holdings_date": WHEN, "positions": rows, "overwrite": True},
        ),
        ("upsert", {"account_uid": ACCOUNT, "time_index": WHEN}),
    ]


def test_api_holdings_read_sets_and_snapshots_through_markets(monkeypatch) -> None:
    from api.app.services import holdings
    from msm.api.accounts import AccountHoldingsSet, AccountHoldingsSnapshots

    sets = [
        SimpleNamespace(uid="s2", time_index=WHEN),
        SimpleNamespace(uid="s1", time_index=WHEN - dt.timedelta(days=1)),
    ]
    set_filters: list[dict[str, Any]] = []
    snapshot_reads: list[dict[str, Any]] = []

    def set_filter(cls, **kwargs):
        set_filters.append(kwargs)
        rows = list(sets)
        if "uid" in kwargs:
            rows = [item for item in rows if item.uid == kwargs["uid"]]
        if "time_index__lte" in kwargs:
            rows = [item for item in rows if item.time_index <= kwargs["time_index__lte"]]
        return rows

    def snapshots_get_many(cls, **kwargs):
        snapshot_reads.append(kwargs)
        by_time = {item.time_index: item for item in sets}
        return [
            {
                "holdings_set_uid": by_time[when].uid,
                "holdings": [
                    {
                        "time_index": when.isoformat(),
                        "asset_identifier": "USDT__BINANCE",
                        "quantity": "10",
                        "direction": 1,
                        "extra_details": {"binance_asset": "USDT"},
                    }
                ],
            }
            for when in kwargs["holdings_dates"]
        ]

    monkeypatch.setattr(AccountHoldingsSet, "filter", classmethod(set_filter))
    monkeypatch.setattr(AccountHoldingsSnapshots, "get_many", classmethod(snapshots_get_many))

    every = holdings.list_holdings(ACCOUNT, limit=10, offset=0)
    latest = holdings.list_holdings(
        ACCOUNT, limit=10, offset=0, as_of=WHEN - dt.timedelta(hours=1), latest_only=True
    )
    snapshot = holdings.get_holdings_snapshot(ACCOUNT, "s1")

    assert [item["holdings_set_uid"] for item in every.model_dump()["items"]] == ["s2", "s1"]
    assert [item["holdings_set_uid"] for item in latest.model_dump()["items"]] == ["s1"]
    assert set_filters[0] == {
        "account_uid": ACCOUNT,
        "order_by": "-time_index",
        "limit": holdings.MAX_HOLDINGS_SETS,
    }
    assert set_filters[1]["time_index__lte"] == WHEN - dt.timedelta(hours=1)
    assert snapshot["holdings_set_uid"] == "s1"
    assert snapshot["positions"][0]["quantity"] == 10.0
    # One snapshot call per listing, never one per holdings set.
    assert snapshot_reads == [
        {
            "account_uid": ACCOUNT,
            "holdings_dates": [WHEN, WHEN - dt.timedelta(days=1)],
            "limit": 2,
        },
        {"account_uid": ACCOUNT, "holdings_dates": [WHEN - dt.timedelta(days=1)], "limit": 1},
        {"account_uid": ACCOUNT, "holdings_dates": [WHEN - dt.timedelta(days=1)], "limit": 1},
    ]


def test_api_accounts_page_own_detail_rows_and_hydrate_accounts_in_one_call(monkeypatch) -> None:
    from api.app.services import accounts
    from msm.api.accounts import Account

    spot, futures = str(uuid.uuid4()), str(uuid.uuid4())
    filters: list[dict[str, Any]] = []

    def account_filter(cls, **kwargs):
        filters.append(kwargs)
        return [
            Account.model_validate(
                {
                    "uid": spot,
                    "unique_identifier": "aaaa__BINANCE",
                    "account_name": "Spot",
                    "account_is_active": True,
                    "metadata_json": {"provider": "binance", "account_family": "spot"},
                }
            ),
            Account.model_validate(
                {
                    "uid": futures,
                    "unique_identifier": "bbbb__BINANCE_FUTURES",
                    "account_name": "Futures",
                    "metadata_json": {"provider": "binance", "account_family": "usdm_futures"},
                }
            ),
        ]

    monkeypatch.setattr(Account, "filter", classmethod(account_filter))
    monkeypatch.setattr(accounts, "_registered_account_uids", lambda owner=None: sorted([spot, futures]))
    monkeypatch.setattr(accounts, "_detail_row", lambda account_uid, family: {})

    page = accounts.list_accounts(
        limit=10, offset=0, search="spot", active=True, is_paper=None, ordering="account_name"
    )

    assert filters == [{"uid__in": sorted([spot, futures]), "limit": 2}]
    assert [item["uid"] for item in page.model_dump()["items"]] == [spot]


def test_asset_snapshots_are_published_through_the_markets_composite(monkeypatch) -> None:
    from msm.api.assets import AssetSnapshotPublication, AssetSnapshots

    from src.assets.asset_snapshots import publish_asset_current_snapshots

    published: list[list[dict[str, Any]]] = []
    monkeypatch.setattr(
        AssetSnapshots,
        "publish",
        classmethod(
            lambda cls, rows: published.append(rows)
            or AssetSnapshotPublication(written=len(rows), skipped=0)
        ),
    )

    # ms-markets 3.4.0 answers what it wrote and what it skipped as unchanged, not a count.
    assert publish_asset_current_snapshots(
        [{"asset_identifier": "BTC__BINANCE", "symbol": "BTC"}], time_index=WHEN
    ) == AssetSnapshotPublication(written=1, skipped=0)
    assert [row["asset_identifier"] for row in published[0]] == ["BTC__BINANCE"]


def test_universe_listing_reads_categories_and_member_counts_once(monkeypatch) -> None:
    from msm.api.assets import AssetCategory, AssetCategoryMembership

    from src.universes import materialized

    category_a, category_b = uuid.uuid4(), uuid.uuid4()
    rows = [
        {
            "uid": uuid.uuid4(),
            "source_uid": uuid.uuid4(),
            "asset_category_uid": category,
            "is_locked": False,
            "created_at": WHEN,
            "updated_at": WHEN,
            "name": name,
            "source_kind": "market_cap",
            "provider": "coinlore",
            "top_n": 10,
            "denomination": "USD",
            "exclude_stablecoins": True,
            "excluded_currency_symbols": [],
        }
        for category, name in ((category_a, "Top A"), (category_b, "Top B"))
    ]
    calls: list[tuple[str, dict[str, Any]]] = []

    def category_filter(cls, **kwargs):
        calls.append(("categories", kwargs))
        return [
            SimpleNamespace(uid=category_a, unique_identifier="A", display_name="Zeta", description=None),
            SimpleNamespace(uid=category_b, unique_identifier="B", display_name="Alpha", description=None),
        ]

    def membership_filter(cls, **kwargs):
        calls.append(("memberships", kwargs))
        return [SimpleNamespace(category_uid=category_b, asset_uid=uuid.uuid4())] * 3

    monkeypatch.setattr(materialized, "_universe_source_rows", lambda **kwargs: rows)
    monkeypatch.setattr(AssetCategory, "filter", classmethod(category_filter))
    monkeypatch.setattr(AssetCategoryMembership, "filter", classmethod(membership_filter))

    items, total = materialized.list_asset_universes(limit=1, offset=0, ordering="display_name")

    assert total == 2
    assert [(item["display_name"], item["asset_count"]) for item in items] == [("Alpha", 3)]
    assert [name for name, _ in calls] == ["categories", "memberships"]
    assert calls[1][1]["category_uid__in"] == [str(category_b)]


def test_universe_delete_replaces_memberships_with_an_empty_set(monkeypatch) -> None:
    from msm.api.assets import AssetCategory

    from src.universes import materialized

    category_uid = str(uuid.uuid4())
    universe_uid = str(uuid.uuid4())
    calls: list[tuple[str, Any]] = []
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_view",
        lambda uid: {
            "source_kind": "market_cap",
            "source_uid": "source",
            "asset_category_uid": category_uid,
            "asset_count": 4,
        },
    )
    monkeypatch.setattr(
        AssetCategory,
        "replace_memberships",
        classmethod(lambda cls, **kwargs: calls.append(("replace", kwargs)) or []),
    )
    monkeypatch.setattr(
        AssetCategory, "delete", classmethod(lambda cls, uid: calls.append(("delete", uid)))
    )
    monkeypatch.setattr(
        materialized.AssetUniverse, "delete", classmethod(lambda cls, uid: calls.append(("own", uid)))
    )

    result = materialized.delete_asset_universe(universe_uid)

    assert result["deleted"] is True
    assert calls == [
        ("replace", {"category_uid": category_uid, "asset_uids": []}),
        ("own", universe_uid),
        ("delete", category_uid),
    ]


def test_currency_spot_details_are_read_with_currency_spot_filter(monkeypatch) -> None:
    from msm.api.assets import CurrencySpot

    from src.assets import binance_spot

    pair, base, quote = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    calls: list[dict[str, Any]] = []
    spot = CurrencySpot.model_validate(
        {
            "asset_uid": pair,
            "unique_identifier": "BTC/USDT__BINANCE",
            "base_currency_uid": base,
            "quote_currency_uid": quote,
        }
    )
    monkeypatch.setattr(binance_spot, "create_spot_markets_runtime", lambda **kwargs: None)
    monkeypatch.setattr(
        CurrencySpot, "filter", classmethod(lambda cls, **kw: calls.append(kw) or [spot])
    )
    row = {"asset_uid": pair, "base_currency_uid": base, "quote_currency_uid": quote}

    assert binance_spot._query_currency_spot_details_by_asset_uid([str(pair)]) == {pair: row}
    assert binance_spot._query_currency_spot_details_by_relation(
        base_currency_uids={base}, quote_currency_uids={quote}
    ) == [row]
    assert calls == [
        {"asset_uids": [pair], "limit": 1},
        {"base_currency_uids": [base], "quote_currency_uids": [quote], "limit": 500},
    ]


def test_future_details_are_read_with_future_filter(monkeypatch) -> None:
    from msm.api.derivatives import Future

    from src.assets import binance_futures_msm

    future_uid, index_uid, usdt = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    calls: list[dict[str, Any]] = []
    future = Future.model_validate(
        {
            "asset_uid": future_uid,
            "unique_identifier": "BTC/USDT__BINANCE_FUTURES",
            "kind": "PERPETUAL",
            "underlying_index_uid": index_uid,
            "quote_unit": "USDT",
            "settlement_asset": usdt,
            "margin_asset": usdt,
            "settlement_model": "LINEAR",
            "settlement_method": "CASH",
            "contract_size": "1",
            "contract_unit": "BTC",
        }
    )
    monkeypatch.setattr(
        binance_futures_msm, "create_futures_markets_runtime", lambda **kwargs: None
    )
    monkeypatch.setattr(
        Future, "filter", classmethod(lambda cls, **kw: calls.append(kw) or [future])
    )

    details = binance_futures_msm.query_future_details_by_asset_uid([future_uid])
    related = binance_futures_msm._query_future_details_by_underlying_index_uid([index_uid])

    assert details[future_uid]["kind"] == "PERPETUAL"
    assert details[future_uid]["settlement_model"] == "LINEAR"
    assert binance_futures_msm._future_relation_key_from_row(related[0])[:2] == (
        "PERPETUAL",
        str(index_uid),
    )
    assert calls == [
        {"asset_uids": [future_uid], "limit": 1},
        {"underlying_index_uids": [index_uid], "limit": 500},
    ]


def test_filter_rows_pages_until_a_short_page() -> None:
    from src.markets_api import filter_rows

    calls: list[dict[str, Any]] = []

    class Rows:
        @classmethod
        def filter(cls, **kwargs):
            calls.append(kwargs)
            return list(range(2)) if kwargs["offset"] == 0 else [99]

    assert filter_rows(Rows, page_size=2, category_uid="c") == [0, 1, 99]
    assert [call["offset"] for call in calls] == [0, 2]


# Markets table classes and storages a module would import to build a statement or attach a table.
MARKETS_TABLE_NAMES = {
    "AccountGroupTable",
    "AccountHoldingsSetTable",
    "AccountHoldingsStorage",
    "AccountTable",
    "AssetCategoryMembershipTable",
    "AssetCategoryTable",
    "AssetSnapshotsStorage",
    "AssetTable",
    "AssetTypeTable",
    "CalendarDateTable",
    "CalendarSessionTable",
    "CalendarTable",
    "CurrencySpotAssetDetailsTable",
    "FutureAssetDetailsTable",
    "IndexTable",
    "InterpolatedPricesStorage",
    "PortfolioCalendarEventsStorage",
    "PortfolioEventLedgerStorage",
    "PortfolioRebalanceStateStorage",
    "PortfolioTable",
    "PortfoliosStorage",
    "PortfolioWeightsStorage",
    "SignalMetadataTable",
    "SignalWeightsStorage",
    "TargetPositionsStorage",
    "portfolio_sqlalchemy_models",
}

# Modules that import a Markets table class only as a foreign-key target of their own tables.
FOREIGN_KEY_ONLY = {
    "src/account/binance_account_details.py",
    "src/assets/binance_asset_characteristics.py",
    "src/data_nodes/binance_bars_storage.py",
    "src/funding/storage.py",
    "src/market_cap_storage.py",
    "src/portfolios/configurations.py",
    "src/portfolios/marks.py",
    "src/universes/derived_registry.py",
    "src/universes/registry.py",
}

# Modules allowed to name Markets tables for another, documented reason.
DOCUMENTED_EXCEPTIONS = {
    # The migration providers copy FK targets into their metadata; nothing is attached.
    "src/migrations/__init__.py": {"AccountGroupTable", "AccountTable", "AssetCategoryTable", "AssetTable", "CalendarTable", "IndexTable", "PortfolioTable", "SignalMetadataTable"},
    "src/portfolios/interpolated_prices_migration.py": {"AssetTable"},
}


def _python_files() -> list[Path]:
    files: list[Path] = []
    for folder in ("src", "api", "scripts", "examples", "agents"):
        files.extend(sorted((ROOT / folder).rglob("*.py")))
    return [path for path in files if "__pycache__" not in path.parts]


def _imported_markets_names(tree: ast.AST) -> set[str]:
    return {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in {"msm", "msm_portfolios"}
        for alias in node.names
        if alias.name in MARKETS_TABLE_NAMES
    }


def test_no_module_builds_a_statement_on_a_markets_table() -> None:
    """Markets tables appear only as foreign-key targets and in the documented ms-markets gaps."""

    offenders: dict[str, list[str]] = {}
    for path in _python_files():
        relative = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text())
        imported = _imported_markets_names(tree)
        if not imported:
            continue
        if relative in FOREIGN_KEY_ONLY:
            # Every use must be inside a ForeignKey(...) declaration.
            inside_foreign_keys = {
                id(name)
                for call in ast.walk(tree)
                if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "ForeignKey"
                for name in ast.walk(call)
                if isinstance(name, ast.Name)
            }
            stray = sorted(
                {
                    node.id
                    for node in ast.walk(tree)
                    if isinstance(node, ast.Name)
                    and node.id in imported
                    and id(node) not in inside_foreign_keys
                }
            )
            if stray:
                offenders[relative] = stray
            continue
        allowed = DOCUMENTED_EXCEPTIONS.get(relative, set())
        if imported - allowed:
            offenders[relative] = sorted(imported - allowed)
    assert offenders == {}


# The core portfolio time series: Markets-owned instances of the contracts this connector writes.
CORE_SERIES_STORAGES = {
    "InterpolatedPricesStorage",
    "PortfolioCalendarEventsStorage",
    "PortfolioEventLedgerStorage",
    "PortfolioRebalanceStateStorage",
    "PortfoliosStorage",
    "PortfolioWeightsStorage",
    "SignalWeightsStorage",
}
# The shared ms-markets moves, whose default source (and rollback target) is the core tables.
SHARED_SERIES_MOVES = {
    "PortfolioSeriesMove",
    "PortfolioSeriesTables",
    "SignalSeriesMove",
    "TableSeriesMove",
    "copy_time_index_rows",
    "run_series_moves",
}
ONE_OFF_MOVE = "src/portfolios/series_cutover.py"


def test_core_series_storages_appear_only_in_the_one_off_move() -> None:
    """No module names a core time-series storage; only the one-off move reaches core tables.

    The move reaches them through the shared ms-markets moves (copy source on a move, target on a
    rollback), so no module may import those either, nor ask for the core slot set.
    """

    offenders: dict[str, list[str]] = {}
    for path in _python_files():
        relative = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text())
        named = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            and (node.module or "").split(".")[0] in {"msm", "msm_portfolios"}
            for alias in node.names
        }
        core_slots = any(
            isinstance(node, ast.Attribute) and node.attr == "core" for node in ast.walk(tree)
        )
        found = sorted(named & CORE_SERIES_STORAGES)
        if relative != ONE_OFF_MOVE:
            found += sorted(named & SHARED_SERIES_MOVES)
        if core_slots:
            found.append(".core()")
        if found:
            offenders[relative] = found
    assert offenders == {}
    move_source = (ROOT / ONE_OFF_MOVE).read_text()
    assert "PortfolioSeriesMove" in move_source and "run_series_moves" in move_source


# Every portfolio updater this connector builds, and the arguments that bind its output tables.
# Without them an ms-markets updater writes its core table.
UPDATER_BINDINGS = {
    "from_signal_configuration": {"output_table"},
    "from_portfolio_configuration": {"output_table"},
    "PortfolioCalendarEvents": {"output_table"},
    "SignalWeights": {"output_table"},
    "QuoteMappedPortfoliosDataNode": {
        "output_table",
        "weights_output_table",
        "rebalance_output_table",
    },
    "ValuationMappedPortfoliosDataNode": {
        "output_table",
        "weights_output_table",
        "rebalance_output_table",
    },
}


def _call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def test_every_portfolio_updater_binds_a_connector_instance() -> None:
    """Signals, calendar events, rebalance state, weights, values, the ledger and interpolation."""

    unbound: list[str] = []
    seen: dict[str, int] = {}
    for path in _python_files():
        relative = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text())
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            name = _call_name(call)
            keywords = {keyword.arg for keyword in call.keywords if keyword.arg}
            if name == "InterpolatedPrices":
                seen[name] = seen.get(name, 0) + 1
                spread = [
                    keyword.value
                    for keyword in call.keywords
                    if keyword.arg is None and isinstance(keyword.value, ast.Call)
                ]
                if not any(
                    _call_name(value) == "interpolated_prices_storage_arguments"
                    for value in spread
                ):
                    unbound.append(f"{relative}:{call.lineno} InterpolatedPrices")
                continue
            required = UPDATER_BINDINGS.get(name or "")
            if required is None:
                continue
            seen[name] = seen.get(name, 0) + 1
            if required - keywords:
                unbound.append(f"{relative}:{call.lineno} {name} {sorted(required - keywords)}")
    assert unbound == []
    # Every kind is built somewhere, so the check is not vacuous.
    assert set(seen) == {"InterpolatedPrices", *UPDATER_BINDINGS}


def test_connector_instances_live_in_its_namespace() -> None:
    from src.portfolios.interpolated_prices_schema import (
        configured_binance_interpolated_prices_storage,
    )
    from src.portfolios.series_instances import provider_series_models

    interpolated = configured_binance_interpolated_prices_storage(
        source_time_index_meta_table_uid="bars-uid", source_cadence="1d"
    )
    for storage in [*provider_series_models(), interpolated]:
        assert storage.__table__.name.startswith("binance_connectors__")
        assert storage.__table__.info["namespace"] == "binance-connectors"


def test_own_row_classes_require_only_own_tables() -> None:
    from src.migrations.registry import metatable_provider_models
    from src.portfolios.configurations import (
        BinanceMarketCapPortfolioConfiguration,
        BinanceMarketCapSignalConfiguration,
        PortfolioRebalanceConfiguration,
    )
    from src.universes.derived_registry import DerivedUniverse, DerivedUniverseMapping
    from src.universes.registry import AssetUniverse
    from src.universes.sources import UniverseSource

    own = set(metatable_provider_models())
    for row_class in (
        AssetUniverse,
        UniverseSource,
        DerivedUniverse,
        DerivedUniverseMapping,
        BinanceMarketCapSignalConfiguration,
        PortfolioRebalanceConfiguration,
        BinanceMarketCapPortfolioConfiguration,
    ):
        assert set(row_class.__required_tables__) <= own, row_class.__name__


def test_workloads_that_call_markets_can_find_the_markets_api() -> None:
    import yaml

    workflow = yaml.safe_load(
        (ROOT / ".mainsequence/workflows/binance-connectors-api.yaml").read_text()
    )
    branches = {
        resource["key"]: {branch["repository"] for branch in resource["access"]["branches"]}
        for resource in workflow["resources"]
    }
    # The migration Job applies only this repository's providers, and the signal dispatcher only
    # reads the signal configuration table and starts runs; neither reaches a Markets registry.
    no_markets = {"migrate-binance-connectors", "binance-market-cap-signal-dispatcher"}
    for key, repositories in branches.items():
        expected = {"MetaTables"} if key in no_markets else {"MetaTables", "MainSequenceMarkets"}
        assert repositories == expected, key


def test_signal_dispatch_reaches_no_markets_registry(monkeypatch) -> None:
    # The signal dispatcher declares no MainSequenceMarkets access: its scheduled run reads the
    # signal configuration table through MetaTables and starts runs of the signal Job. A Markets
    # call added to this path needs that declaration in the workflow file first.
    import msm
    import msm.bootstrap
    import msm.repositories.base

    import mainsequence.client
    import src.portfolios.configurations as configurations
    from src.jobs.dispatch_binance_market_cap_signal import main
    from src.operations.portfolio_jobs import SIGNAL_EXECUTION_PATH, SIGNAL_JOB_NAME

    started: list[list[str]] = []
    statements: list[str] = []

    class SignalJob:
        uid = str(uuid.uuid4())
        name = SIGNAL_JOB_NAME
        execution_path = SIGNAL_EXECUTION_PATH
        image_status = "ready"

        def run_job(self, *, timeout=None, command_args=None):
            started.append(list(command_args))
            return {"job_run_uid": "run-1"}

    class Job:
        @classmethod
        def filter(cls, *, name, timeout):
            return [SignalJob()] if name == SIGNAL_JOB_NAME else []

    class JobRun:
        @classmethod
        def iter_filter(cls, **kwargs):
            return iter(())

    runtime = SimpleNamespace(context=SimpleNamespace(timeout=None))
    configuration_uid = str(uuid.uuid4())
    monkeypatch.setattr(mainsequence.client, "Job", Job)
    monkeypatch.setattr(mainsequence.client, "JobRun", JobRun)
    monkeypatch.setattr(msm, "start_engine", lambda **kwargs: runtime)
    monkeypatch.setattr(msm.bootstrap, "resolve_runtime", lambda **kwargs: runtime)
    monkeypatch.setattr(
        msm.repositories.base,
        "compile_markets_statement",
        lambda statement, **kwargs: statements.append(str(statement)) or "operation",
    )
    monkeypatch.setattr(
        msm.repositories.base, "execute_markets_operation", lambda operation, **kwargs: {}
    )
    monkeypatch.setattr(
        configurations,
        "operation_result_rows",
        lambda result: [
            {
                "uid": configuration_uid,
                "name": "top 10",
                "description": None,
                "universe_uid": str(uuid.uuid4()),
                "weighting_method": "market_cap",
                "maximum_forward_fill_seconds": 172_800,
                "scheduled": True,
                "created_at": WHEN,
                "updated_at": WHEN,
            }
        ],
    )
    with (
        patch("msm.bootstrap.get_runtime", side_effect=_no_runtime),
        patch(
            "msm.client.MarketsClient.from_environment",
            side_effect=AssertionError("the signal dispatch reached the Markets API"),
        ),
    ):
        assert main(["--scheduled"]) == 0

    assert started == [["--configuration-uid", configuration_uid]]
    assert len(statements) == 1
    assert "binance_connectors__market_cap_signal_configuration" in statements[0]
