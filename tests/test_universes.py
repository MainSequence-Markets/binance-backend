from __future__ import annotations

import datetime as dt
import pickle
import uuid
from dataclasses import FrozenInstanceError
from decimal import Decimal
from types import SimpleNamespace

import pytest

from src.universes.coinlore import CoinLoreMarketCapRecord
from src.universes.services import build_market_cap_universe_plan
from src.universes.sources import UniverseSource, normalize_source_values


def _source(
    *,
    top_n: int = 2,
    exclude_stablecoins: bool = True,
    excluded_currency_symbols: tuple[str, ...] = (),
) -> UniverseSource:
    now = dt.datetime(2026, 9, 10, tzinfo=dt.timezone.utc)
    return UniverseSource(
        uid=uuid.uuid4(),
        name="Top crypto",
        source_kind="market_cap",
        provider="coinlore",
        top_n=top_n,
        denomination="USD",
        exclude_stablecoins=exclude_stablecoins,
        excluded_currency_symbols=excluded_currency_symbols,
        enabled=True,
        created_at=now,
        updated_at=now,
    )


def _record(provider_id: str, symbol: str, rank: int, market_cap: str):
    return CoinLoreMarketCapRecord(
        provider_id=provider_id,
        symbol=symbol,
        name=symbol,
        rank=rank,
        market_cap=Decimal(market_cap),
    )


def test_source_normalization_enforces_supported_semantics() -> None:
    assert normalize_source_values(name=" Top 10 ", top_n=10) == {
        "name": "Top 10",
        "source_kind": "market_cap",
        "provider": "coinlore",
        "top_n": 10,
        "denomination": "USD",
        "exclude_stablecoins": True,
        "excluded_currency_symbols": [],
        "excluded_currency_symbols_hash": (
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        ),
    }
    with pytest.raises(ValueError, match="between"):
        normalize_source_values(name="bad", top_n=0)
    with pytest.raises(ValueError, match="coinlore"):
        normalize_source_values(name="bad", top_n=1, provider="other")
    normalized = normalize_source_values(
        name="Top 10 excluding coins",
        top_n=10,
        excluded_currency_symbols=[" xrp ", "DOGE", "xrp"],
    )
    assert normalized["excluded_currency_symbols"] == ["DOGE", "XRP"]


def test_source_creation_reuses_existing_semantic_configuration(monkeypatch) -> None:
    from msm import bootstrap
    from msm.repositories import crud

    from src.universes import sources

    existing = _source(top_n=25)
    monkeypatch.setattr(sources, "_start_runtime", lambda: None)
    monkeypatch.setattr(
        bootstrap,
        "resolve_runtime",
        lambda **_kwargs: SimpleNamespace(context=object()),
    )
    monkeypatch.setattr(
        sources,
        "_find_source_by_semantic_values",
        lambda **_kwargs: existing,
    )
    monkeypatch.setattr(
        crud,
        "create_model",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Existing semantic source must not be inserted again.")
        ),
    )

    result = sources.create_universe_source(name=existing.name, top_n=existing.top_n)

    assert result is existing


def test_source_creation_recovers_concurrent_unique_conflict(monkeypatch) -> None:
    from msm import bootstrap
    from msm.repositories import crud

    from mainsequence.client.exceptions import ConflictError
    from src.universes import sources

    existing = _source(top_n=25)
    reads = iter((None, existing))
    monkeypatch.setattr(sources, "_start_runtime", lambda: None)
    monkeypatch.setattr(
        bootstrap,
        "resolve_runtime",
        lambda **_kwargs: SimpleNamespace(context=object()),
    )
    monkeypatch.setattr(
        sources,
        "_find_source_by_semantic_values",
        lambda **_kwargs: next(reads),
    )
    monkeypatch.setattr(
        crud,
        "create_model",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ConflictError("duplicate")),
    )

    result = sources.create_universe_source(name=existing.name, top_n=existing.top_n)

    assert result is existing


def test_user_facing_universe_creation_owns_internal_source_lifecycle(monkeypatch) -> None:
    from msm import base

    from src.universes import materialized, sources

    source_uid = uuid.uuid4()
    source = _source(top_n=25, excluded_currency_symbols=("DOGE", "XRP")).model_copy(
        update={"uid": source_uid, "name": "Top crypto by market cap"}
    )
    calls: dict[str, object] = {}
    monkeypatch.setattr(base, "new_markets_uid", lambda: source_uid)
    monkeypatch.setattr(
        sources,
        "create_universe_source",
        lambda **kwargs: calls.setdefault("source", kwargs) and source,
    )
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_by_source_uid",
        lambda _source_uid: None,
    )
    monkeypatch.setattr(
        materialized,
        "create_asset_universe_configuration",
        lambda **kwargs: calls.setdefault("universe", kwargs) and {"uid": "universe-1"},
    )
    monkeypatch.setattr(
        sources,
        "delete_universe_source",
        lambda _source_uid: (_ for _ in ()).throw(
            AssertionError("Successful creation must not roll back its source.")
        ),
    )

    result = materialized.create_market_cap_asset_universe(
        name="Top crypto by market cap",
        top_n=25,
        excluded_currency_symbols=["DOGE", "XRP"],
    )

    assert result == {"uid": "universe-1"}
    assert calls["source"] == {
        "uid": source_uid,
        "name": "Top crypto by market cap",
        "source_kind": "market_cap",
        "provider": "coinlore",
        "top_n": 25,
        "denomination": "USD",
        "exclude_stablecoins": True,
        "excluded_currency_symbols": ["DOGE", "XRP"],
        "enabled": True,
    }
    assert calls["universe"] == {
        "source_uid": source_uid,
        "display_name": "Top crypto by market cap",
    }


def test_user_facing_universe_creation_rolls_back_new_internal_source(monkeypatch) -> None:
    from msm import base

    from src.universes import materialized, sources

    source_uid = uuid.uuid4()
    source = _source(top_n=25).model_copy(
        update={"uid": source_uid, "name": "Top crypto by market cap"}
    )
    deleted: list[uuid.UUID] = []
    monkeypatch.setattr(base, "new_markets_uid", lambda: source_uid)
    monkeypatch.setattr(sources, "create_universe_source", lambda **_kwargs: source)
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_by_source_uid",
        lambda _source_uid: None,
    )
    monkeypatch.setattr(
        materialized,
        "create_asset_universe_configuration",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("category failed")),
    )
    monkeypatch.setattr(sources, "delete_universe_source", deleted.append)

    with pytest.raises(RuntimeError, match="category failed"):
        materialized.create_market_cap_asset_universe(
            name="Top crypto by market cap",
            top_n=25,
        )

    assert deleted == [source_uid]


def test_market_cap_plan_applies_explicit_currency_exclusions_before_top_n() -> None:
    plan = build_market_cap_universe_plan(
        _source(
            top_n=2,
            exclude_stablecoins=False,
            excluded_currency_symbols=("DOGE",),
        ),
        provider_records=[
            _record("1", "BTC", 1, "100"),
            _record("2", "DOGE", 2, "90"),
            _record("3", "ETH", 3, "80"),
        ],
        binance_currency_symbols={"BTC", "DOGE", "ETH"},
        existing_assets_by_identifier={},
    )

    assert plan.selected_symbols == ("BTC", "ETH")
    assert plan.excluded_currency_symbols == ("DOGE",)
    assert plan.exclusions == ({"symbol": "DOGE", "reason": "excluded_currency_symbol"},)
    assert not plan.blockers


def test_market_cap_plan_selects_base_currency_assets_and_filters_stablecoins() -> None:
    btc_uid = uuid.uuid4()
    existing = {
        "BTC__BINANCE": SimpleNamespace(uid=btc_uid, asset_type="currency"),
    }
    plan = build_market_cap_universe_plan(
        _source(top_n=2),
        provider_records=[
            _record("90", "USDT", 1, "150000000000"),
            _record("1", "BTC", 2, "1000000000000"),
            _record("80", "ETH", 3, "500000000000"),
        ],
        binance_currency_symbols={"BTC", "ETH", "USDT"},
        existing_assets_by_identifier=existing,
        observed_at=dt.datetime(2026, 9, 10, tzinfo=dt.timezone.utc),
    )

    assert plan.selected_symbols == ("BTC", "ETH")
    assert plan.asset_identifiers_by_symbol == {
        "BTC": "BTC__BINANCE",
        "ETH": "ETH__BINANCE",
    }
    assert plan.asset_uids_by_symbol == {"BTC": str(btc_uid)}
    assert plan.missing_asset_identifiers == ("ETH__BINANCE",)
    assert plan.exclusions == ({"symbol": "USDT", "reason": "stablecoin"},)
    assert not plan.blockers


def test_market_cap_plan_reports_collisions_and_catalog_blockers() -> None:
    plan = build_market_cap_universe_plan(
        _source(top_n=1, exclude_stablecoins=False),
        provider_records=[
            _record("a", "ABC", 1, "10"),
            _record("b", "ABC", 2, "9"),
            _record("c", "XYZ", 3, "8"),
        ],
        binance_currency_symbols={"XYZ"},
        existing_assets_by_identifier={},
    )

    assert plan.selected_symbols == ("XYZ",)
    assert plan.collisions == {"ABC": ("a", "b")}
    assert any("ambiguous" in blocker for blocker in plan.blockers)


def test_market_cap_plan_skips_non_binance_symbols_before_top_n_selection() -> None:
    plan = build_market_cap_universe_plan(
        _source(top_n=1, exclude_stablecoins=False),
        provider_records=[
            _record("a", "OFFCAT", 1, "10"),
            _record("b", "BTC", 2, "9"),
        ],
        binance_currency_symbols={"BTC"},
        existing_assets_by_identifier={},
    )

    assert plan.selected_symbols == ("BTC",)
    assert {item["reason"] for item in plan.exclusions} == {"not_in_binance_catalog"}
    assert not plan.blockers


def test_universe_tables_use_distinct_project_contracts() -> None:
    from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from src.universes.registry import AssetUniverseTable
    from src.universes.sources import UniverseSourceTable

    assert UniverseSourceTable.__markets_base_identifier__ == "UniverseSource"
    assert AssetUniverseTable.__markets_base_identifier__ == "AssetUniverse"
    assert "is_locked" in AssetUniverseTable.__table__.columns
    assert "is_active" not in AssetUniverseTable.__table__.columns
    assert AssetUniverseTable.__table__.columns["is_locked"].default.arg is False
    assert any(
        {column.name for column in index.columns} == {"is_locked"}
        for index in AssetUniverseTable.__table__.indexes
    )
    assert BaseCurrencyMarketCapStorage.__markets_base_identifier__ == "BinanceMarketCapTS"
    assert BaseCurrencyMarketCapStorage.__index_names__ == ["time_index", "asset_identifier"]
    assert BaseCurrencyMarketCapStorage.__cadence__ == "1d"
    assert set(BaseCurrencyMarketCapStorage.__table__.columns.keys()) == {
        "time_index",
        "asset_identifier",
        "market_cap",
        "price",
        "volume",
    }
    source_indexes = list(UniverseSourceTable.__table__.indexes)
    assert any(
        index.unique
        and {column.name for column in index.columns}
        == {
            "source_kind",
            "provider",
            "top_n",
            "denomination",
            "exclude_stablecoins",
            "excluded_currency_symbols_hash",
        }
        for index in source_indexes
    )


def test_locked_universe_is_rejected_before_provider_extraction(monkeypatch) -> None:
    from src.universes import services

    universe_uid = uuid.uuid4()
    monkeypatch.setattr(
        services,
        "require_asset_universe_links",
        lambda _uid: (
            SimpleNamespace(uid=universe_uid, is_locked=True),
            SimpleNamespace(enabled=True),
            SimpleNamespace(),
        ),
    )

    with pytest.raises(ValueError, match="is locked"):
        services.plan_asset_universe(universe_uid)


def test_market_cap_plan_is_frozen_and_pickle_safe() -> None:
    plan = build_market_cap_universe_plan(
        _source(top_n=1, exclude_stablecoins=False),
        provider_records=[_record("1", "BTC", 1, "10")],
        binance_currency_symbols={"BTC"},
        existing_assets_by_identifier={},
    )

    restored = pickle.loads(pickle.dumps(plan))

    assert restored.summary() == plan.summary()
    with pytest.raises(FrozenInstanceError):
        plan.top_n = 2


def test_asset_universe_creation_recovers_concurrent_source_link_conflict(monkeypatch) -> None:
    from msm import base
    from msm.api.assets import AssetCategory

    from mainsequence.client.exceptions import ConflictError
    from src.assets import msm_runtime
    from src.universes import materialized, sources

    source_uid = uuid.uuid4()
    winner_uid = uuid.uuid4()
    category_uid = uuid.uuid4()
    source = _source(top_n=1, exclude_stablecoins=False).model_copy(
        update={
            "uid": source_uid,
            "name": "Stablecoins",
            "source_kind": "stablecoins",
            "provider": "manual",
        }
    )
    winner = SimpleNamespace(uid=winner_uid)
    reads = iter((None, winner))
    deleted_categories: list[uuid.UUID] = []
    monkeypatch.setattr(sources, "get_universe_source", lambda _uid: source)
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_by_source_uid",
        lambda _uid: next(reads),
    )
    monkeypatch.setattr(base, "new_markets_uid", lambda: uuid.uuid4())
    monkeypatch.setattr(msm_runtime, "create_universe_markets_runtime", lambda: None)
    monkeypatch.setattr(
        AssetCategory,
        "create",
        lambda **_kwargs: SimpleNamespace(uid=category_uid),
    )
    monkeypatch.setattr(
        materialized,
        "create_asset_universe_row",
        lambda **_kwargs: (_ for _ in ()).throw(ConflictError("duplicate source link")),
    )
    monkeypatch.setattr(
        AssetCategory,
        "delete",
        lambda uid: deleted_categories.append(uid),
    )
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_view",
        lambda uid: {"uid": str(uid), "asset_count": 0},
    )

    created = materialized.create_asset_universe_configuration(
        source_uid=source_uid,
        display_name="Stablecoins",
    )

    assert created["uid"] == str(winner_uid)
    assert deleted_categories == [category_uid]


def test_stablecoin_source_uses_manual_membership_semantics() -> None:
    from src.universes.sources import normalize_currency_symbols

    assert normalize_currency_symbols([" usdt ", "USD0++", "usdt"]) == (
        "USD0++",
        "USDT",
    )
    assert (
        normalize_source_values(
            name="Stablecoins",
            source_kind="stablecoins",
            provider="manual",
            top_n=1,
            denomination="USD",
            exclude_stablecoins=False,
            excluded_currency_symbols=[],
        )["source_kind"]
        == "stablecoins"
    )
    with pytest.raises(ValueError, match="top_n=1"):
        normalize_source_values(
            name="Stablecoins",
            source_kind="stablecoins",
            provider="manual",
            top_n=2,
            exclude_stablecoins=False,
        )


def test_ensure_stablecoin_universe_creates_and_materializes_defaults(monkeypatch) -> None:
    from src import stablecoins
    from src.universes import materialized, sources

    source_uid = uuid.uuid4()
    source = _source(top_n=1, exclude_stablecoins=False).model_copy(
        update={
            "uid": source_uid,
            "name": "Stablecoins",
            "source_kind": "stablecoins",
            "provider": "manual",
        }
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(sources, "get_stablecoin_universe_source", lambda: None)
    monkeypatch.setattr(
        sources,
        "create_universe_source",
        lambda **kwargs: captured.setdefault("source", kwargs) and source,
    )
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_by_source_uid",
        lambda _source_uid: None,
    )
    monkeypatch.setattr(
        materialized,
        "create_asset_universe_configuration",
        lambda **kwargs: (
            captured.setdefault("universe", kwargs)
            and {"uid": "stablecoin-universe", "asset_count": 0}
        ),
    )
    monkeypatch.setattr(
        materialized,
        "replace_stablecoin_universe_symbols",
        lambda universe_uid, **kwargs: (
            captured.setdefault("membership", (universe_uid, kwargs))
            and {"uid": universe_uid, "asset_count": len(kwargs["currency_symbols"])}
        ),
    )

    result = materialized.ensure_stablecoin_asset_universe()

    assert captured["source"] == {
        "name": "Stablecoins",
        "source_kind": "stablecoins",
        "provider": "manual",
        "top_n": 1,
        "denomination": "USD",
        "exclude_stablecoins": False,
        "excluded_currency_symbols": [],
        "enabled": True,
    }
    assert captured["universe"] == {
        "source_uid": source_uid,
        "display_name": "Stablecoins",
    }
    universe_uid, membership = captured["membership"]
    assert universe_uid == "stablecoin-universe"
    assert membership["currency_symbols"] == sorted(stablecoins.STABLE_COINS_SYMBOLS)
    assert result["asset_count"] == len(stablecoins.STABLE_COINS_SYMBOLS)


def test_ensure_stablecoin_universe_preserves_user_membership(monkeypatch) -> None:
    from src.universes import materialized, sources

    source_uid = uuid.uuid4()
    universe_uid = uuid.uuid4()
    source = _source(top_n=1, exclude_stablecoins=False).model_copy(
        update={
            "uid": source_uid,
            "name": "Stablecoins",
            "source_kind": "stablecoins",
            "provider": "manual",
        }
    )
    monkeypatch.setattr(sources, "get_stablecoin_universe_source", lambda: source)
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_by_source_uid",
        lambda _source_uid: SimpleNamespace(uid=universe_uid),
    )
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_view",
        lambda _universe_uid: {"uid": str(universe_uid), "asset_count": 2},
    )
    monkeypatch.setattr(
        materialized,
        "create_asset_universe_configuration",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("Existing Stablecoins Universe must be reused.")
        ),
    )
    monkeypatch.setattr(
        materialized,
        "replace_stablecoin_universe_symbols",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("User-maintained non-empty membership must be preserved.")
        ),
    )

    assert materialized.ensure_stablecoin_asset_universe()["asset_count"] == 2


def test_replace_stablecoin_membership_registers_before_replacing(monkeypatch) -> None:
    from msm.api.assets import AssetCategory

    from src.universes import materialized, services

    universe_uid = uuid.uuid4()
    category_uid = uuid.uuid4()
    calls: list[tuple[str, object]] = []
    monkeypatch.setattr(
        materialized,
        "require_asset_universe_links",
        lambda _uid: (
            SimpleNamespace(
                uid=universe_uid,
                asset_category_uid=category_uid,
                is_locked=False,
            ),
            SimpleNamespace(source_kind="stablecoins"),
            SimpleNamespace(uid=category_uid),
        ),
    )
    monkeypatch.setattr(
        services,
        "register_currency_assets",
        lambda symbols: {
            symbol: SimpleNamespace(uid=uuid.uuid5(uuid.NAMESPACE_DNS, symbol))
            for symbol in symbols
        },
    )
    monkeypatch.setattr(
        AssetCategory,
        "replace_memberships",
        lambda **kwargs: (
            calls.append(("replace", kwargs)) or [SimpleNamespace() for _ in kwargs["asset_uids"]]
        ),
    )
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_view",
        lambda _uid: {"uid": str(universe_uid), "asset_count": 2},
    )

    result = materialized.replace_stablecoin_universe_symbols(
        universe_uid,
        currency_symbols=[" usdt ", "USDC", "usdt"],
    )

    assert calls[0][0] == "replace"
    assert len(calls[0][1]["asset_uids"]) == 2
    assert result["asset_count"] == 2


def test_registering_any_regular_universe_ensures_stablecoins_first(monkeypatch) -> None:
    from msm import base
    from msm.api.assets import AssetCategory

    from src.assets import msm_runtime
    from src.universes import materialized, sources

    source_uid = uuid.uuid4()
    universe_uid = uuid.uuid4()
    category_uid = uuid.uuid4()
    source = _source(top_n=10).model_copy(update={"uid": source_uid})
    calls: list[str] = []
    monkeypatch.setattr(sources, "get_universe_source", lambda _uid: source)
    monkeypatch.setattr(
        materialized,
        "ensure_stablecoin_asset_universe",
        lambda: calls.append("stablecoins") or {"uid": "stablecoin-universe"},
    )
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_by_source_uid",
        lambda _source_uid: None,
    )
    monkeypatch.setattr(base, "new_markets_uid", lambda: universe_uid)
    monkeypatch.setattr(msm_runtime, "create_universe_markets_runtime", lambda: None)
    monkeypatch.setattr(
        AssetCategory,
        "create",
        lambda **_kwargs: calls.append("category") or SimpleNamespace(uid=category_uid),
    )
    monkeypatch.setattr(
        materialized,
        "create_asset_universe_row",
        lambda **_kwargs: calls.append("universe") or SimpleNamespace(uid=universe_uid),
    )
    monkeypatch.setattr(
        materialized,
        "get_asset_universe_view",
        lambda _uid: {"uid": str(universe_uid), "asset_count": 0},
    )

    created = materialized.create_asset_universe_configuration(
        source_uid=source_uid,
        display_name="Top 10",
    )

    assert created["uid"] == str(universe_uid)
    assert calls == ["stablecoins", "category", "universe"]
