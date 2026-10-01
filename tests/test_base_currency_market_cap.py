from __future__ import annotations

import copy
import datetime as dt
import pickle
import uuid
from decimal import Decimal

from src.data_nodes.base_currency_market_cap import (
    BaseCurrencyMarketCapConfig,
    CoinLoreBaseCurrencyMarketCap,
)
from src.universes.coinlore import CoinLoreMarketCapRecord
from src.universes.services import MarketCapUniversePlan


def test_config_identity_is_exactly_universe_uid() -> None:
    universe_uid = uuid.uuid4()
    config = BaseCurrencyMarketCapConfig(universe_uid=universe_uid)

    assert config.model_dump() == {"universe_uid": universe_uid}
    assert set(BaseCurrencyMarketCapConfig.model_fields) == {"universe_uid"}


def test_prepared_plan_emits_utc_ns_currency_market_cap_frame(monkeypatch) -> None:
    universe_uid = uuid.uuid4()
    observed_at = dt.datetime(2026, 9, 10, 12, 30, tzinfo=dt.timezone.utc)
    record = CoinLoreMarketCapRecord(
        provider_id="90",
        symbol="BTC",
        name="Bitcoin",
        rank=1,
        market_cap=Decimal("123.45"),
    )
    plan = MarketCapUniversePlan(
        source_uid=str(uuid.uuid4()),
        universe_uid=str(universe_uid),
        asset_category_uid=str(uuid.uuid4()),
        observed_at=observed_at,
        provider="coinlore",
        denomination="USD",
        top_n=1,
        excluded_currency_symbols=(),
        selected_records=(record,),
        asset_identifiers_by_symbol={"BTC": "BTC__BINANCE"},
        asset_uids_by_symbol={"BTC": str(uuid.uuid4())},
        missing_asset_identifiers=(),
        exclusions=(),
        rejected_records=(),
        collisions={},
        blockers=(),
    )
    # Updater construction intentionally requires a migrated, backend-bound output table.
    # Exercise the pure frame contract without claiming that live registration exists offline.
    node = object.__new__(CoinLoreBaseCurrencyMarketCap)
    node.config = BaseCurrencyMarketCapConfig(universe_uid=universe_uid)
    node._prepared_plan = plan
    node._resolved_plan_cache = None
    monkeypatch.setattr(
        "src.assets.msm_runtime.create_universe_markets_runtime", lambda: None
    )
    monkeypatch.setattr(
        "src.assets.msm_asset_registry.query_msm_assets_by_unique_identifier",
        lambda _identifiers: {
            "BTC__BINANCE": type("Asset", (), {"asset_type": "currency"})()
        },
    )

    frame = node.update()

    assert frame.index.names == ["time_index", "asset_identifier"]
    assert str(frame.index.get_level_values("time_index").dtype) == "datetime64[ns, UTC]"
    assert frame.loc[(observed_at, "BTC__BINANCE"), "market_cap"] == 123.45
    assert list(frame.columns) == ["market_cap", "price", "volume"]
    assert frame.loc[(observed_at, "BTC__BINANCE"), ["price", "volume"]].isna().all()


def test_prepared_plan_stays_outside_updater_configuration_hash(monkeypatch) -> None:
    universe_uid = uuid.uuid4()
    plan = MarketCapUniversePlan(
        source_uid=str(uuid.uuid4()),
        universe_uid=str(universe_uid),
        asset_category_uid=str(uuid.uuid4()),
        observed_at=dt.datetime(2026, 9, 13, tzinfo=dt.timezone.utc),
        provider="coinlore",
        denomination="USD",
        top_n=1,
        excluded_currency_symbols=(),
        selected_records=(
            CoinLoreMarketCapRecord(
                provider_id="90",
                symbol="BTC",
                name="Bitcoin",
                rank=1,
                market_cap=Decimal("123.45"),
            ),
        ),
        asset_identifiers_by_symbol={"BTC": "BTC__BINANCE"},
        asset_uids_by_symbol={"BTC": str(uuid.uuid4())},
        missing_asset_identifiers=(),
        exclusions=(),
        rejected_records=(),
        collisions={},
        blockers=(),
    )

    monkeypatch.setattr(
        "mainsequence.meta_tables.time_index_table_updates.updaters.ensure_registered_output_table",
        lambda value, *, context: value,
    )
    monkeypatch.setattr(
        CoinLoreBaseCurrencyMarketCap,
        "run_after_post_init_routines",
        lambda _self: None,
    )

    node = CoinLoreBaseCurrencyMarketCap(
        config=BaseCurrencyMarketCapConfig(universe_uid=universe_uid)
    )
    node.set_prepared_plan(plan)

    assert "prepared_plan" not in node.build_configuration
    copy.deepcopy(node.build_configuration)
    restored = pickle.loads(pickle.dumps(plan))
    assert restored.summary() == plan.summary()
    assert node._prepared_plan is plan
