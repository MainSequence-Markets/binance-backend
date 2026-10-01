from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from types import SimpleNamespace

from src.portfolios.universe_market_cap_signal import (
    build_derived_market_cap_signal_frame,
)
from src.universes.coinlore import CoinLoreMarketCapRecord
from src.universes.derived import build_derived_universe_plan
from src.universes.derived_registry import DerivedUniverse
from src.universes.sources import UniverseSource


def _record(symbol: str, rank: int) -> CoinLoreMarketCapRecord:
    return CoinLoreMarketCapRecord(
        provider_id=str(rank),
        symbol=symbol,
        name=symbol,
        rank=rank,
        market_cap=Decimal(1000 - rank),
    )


def _perpetual_symbol(
    base: str,
    *,
    quote: str = "USDT",
    margin: str = "USDT",
    status: str = "TRADING",
) -> dict[str, object]:
    return {
        "symbol": f"{base}{quote}",
        "pair": f"{base}{quote}",
        "status": status,
        "contractType": "PERPETUAL",
        "baseAsset": base,
        "quoteAsset": quote,
        "marginAsset": margin,
        "deliveryDate": 4133404800000,
        "onboardDate": 0,
        "filters": [{"filterType": "LOT_SIZE", "stepSize": "0.001"}],
    }


def test_futures_derivation_queries_live_eligibility_without_backfill(monkeypatch) -> None:
    from src.universes import derived as module

    now = dt.datetime(2026, 9, 13, tzinfo=dt.UTC)
    source_universe_uid = uuid.uuid4()
    derived = DerivedUniverse(
        uid=uuid.uuid4(),
        name="Top 2 USDT perpetuals",
        source_universe_uid=source_universe_uid,
        target_type="usdm_perpetual",
        valuation_quote_asset_uid=uuid.uuid4(),
        asset_category_uid=uuid.uuid4(),
        is_locked=False,
        last_materialized_at=None,
        created_at=now,
        updated_at=now,
    )
    source = UniverseSource(
        uid=uuid.uuid4(),
        name="Top crypto",
        source_kind="market_cap",
        provider="coinlore",
        top_n=2,
        denomination="USD",
        exclude_stablecoins=False,
        excluded_currency_symbols=(),
        enabled=True,
        created_at=now,
        updated_at=now,
    )
    monkeypatch.setattr(
        module,
        "require_asset_universe_links",
        lambda _uid: (
            SimpleNamespace(uid=source_universe_uid, is_locked=False, asset_category_uid=uuid.uuid4()),
            source,
            object(),
        ),
    )
    monkeypatch.setattr(
        module,
        "_asset_by_uid",
        lambda _uid: SimpleNamespace(
            uid=derived.valuation_quote_asset_uid,
            unique_identifier="USDT__BINANCE",
            asset_type="currency",
        ),
    )
    records = [_record("AAA", 1), _record("BTC", 2), _record("ETH", 3)]
    exchange_info = {
        "assets": [],
        "symbols": [
            _perpetual_symbol("AAA", status="SETTLING"),
            _perpetual_symbol("BTC"),
            _perpetual_symbol("ETH"),
            _perpetual_symbol("BTC", quote="USDC", margin="USDC"),
        ],
    }
    fetches: list[bool] = []
    monkeypatch.setattr(
        module,
        "fetch_binance_usdm_futures_exchange_info",
        lambda: fetches.append(True) or exchange_info,
    )
    existing = {
        "AAA__BINANCE": SimpleNamespace(uid=uuid.uuid4(), asset_type="currency"),
        "BTC__BINANCE": SimpleNamespace(uid=uuid.uuid4(), asset_type="currency"),
    }

    plan = build_derived_universe_plan(
        derived,
        provider_records=records,
        binance_currency_symbols={"AAA", "BTC", "ETH"},
        spot_exchange_info={"symbols": []},
        existing_assets_by_identifier=existing,
        observed_at=now,
    )

    assert fetches == [True]
    assert plan.market_cap_plan.selected_symbols == ("AAA", "BTC")
    assert [row["source_asset_identifier"] for row in plan.mappings] == [
        "BTC__BINANCE"
    ]
    assert plan.target_asset_identifiers == ("BTC/USDT__BINANCE_FUTURES",)
    assert [row["source_asset_identifier"] for row in plan.mapping_rejections] == [
        "AAA__BINANCE"
    ]
    assert "TRADING" in plan.mapping_rejections[0]["reason"]
    assert plan.futures_registration_plan is not None
    assert plan.futures_registration_plan.summary()["usdm_perpetuals"] == 1
    assert not plan.blockers


def test_derived_signal_is_keyed_by_targets_and_liquidates_removed_targets() -> None:
    import pandas as pd

    observed_at = pd.Timestamp("2026-09-13T00:00:00Z")
    source = pd.DataFrame(
        {"market_cap": [75.0, 25.0]},
        index=pd.MultiIndex.from_tuples(
            [
                (observed_at, "BTC__BINANCE"),
                (observed_at, "ETH__BINANCE"),
            ],
            names=["time_index", "asset_identifier"],
        ),
    )

    result = build_derived_market_cap_signal_frame(
        source,
        target_identifier_by_source={
            "BTC__BINANCE": "BTC/USDT__BINANCE_FUTURES",
            "ETH__BINANCE": "ETH/USDT__BINANCE_FUTURES",
        },
        previous_target_identifiers=["OLD/USDT__BINANCE_FUTURES"],
    )

    weights = result["signal_weight"].droplevel("time_index").to_dict()
    assert weights == {
        "BTC/USDT__BINANCE_FUTURES": 0.75,
        "ETH/USDT__BINANCE_FUTURES": 0.25,
        "OLD/USDT__BINANCE_FUTURES": 0.0,
    }


def test_portfolio_exposure_is_inferred_from_derived_universe(monkeypatch) -> None:
    from src.portfolios import configurations

    derived_uid = uuid.uuid4()
    quote_uid = uuid.uuid4()
    signal = SimpleNamespace(derived_universe_uid=derived_uid)
    monkeypatch.setattr(
        configurations,
        "validate_derived_signal_reference",
        lambda **_kwargs: (
            SimpleNamespace(
                target_type="usdm_perpetual",
                valuation_quote_asset_uid=quote_uid,
            ),
            (),
        ),
    )

    assert (
        configurations.infer_signal_exposure_type(
            signal,
            valuation_quote_asset_uid=quote_uid,
        )
        == "usdm_perpetual"
    )
