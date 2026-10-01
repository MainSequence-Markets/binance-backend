from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace

import pandas as pd
import pytest
from api.app.portfolio_schemas import JobSettingsRequest, PortfolioCreateRequest
from api.app.services.portfolio_resources import portfolio_capabilities

from src.assets.binance_asset_characteristics import (
    BINANCE_USDM_FUTURES_ASSET_FAMILY,
    BinanceAssetCharacteristics,
)
from src.assets.msm_runtime import _api_portfolio_models
from src.portfolios.configurations import (
    BinanceMarketCapPortfolioConfigurationTable,
    normalize_initial_nav,
    normalize_portfolio_exposure_type,
)
from src.portfolios.exposure import (
    select_usdm_perpetual_exposure_mappings,
)
from src.portfolios.exposure_signal import build_exposure_mapped_signal_frame
from src.settings import BINANCE_FUTURES_TYPE

SOURCE_SIGNAL_UID = "source-signal"
BTC = "BTC__BINANCE"
ETH = "ETH__BINANCE"
USDT = "USDT__BINANCE"
BTC_FUTURE = "BTC/USDT__BINANCE_FUTURES"
ETH_FUTURE = "ETH/USDT__BINANCE_FUTURES"
QUOTE_UID = uuid.UUID("11111111-1111-4111-8111-111111111111")
BTC_FUTURE_UID = uuid.UUID("22222222-2222-4222-8222-222222222222")
ETH_FUTURE_UID = uuid.UUID("33333333-3333-4333-8333-333333333333")
NOW = dt.datetime(2026, 9, 12, tzinfo=dt.UTC)


def _characteristics(
    identifier: str,
    *,
    asset_uid: uuid.UUID,
    base: str,
    symbol: str,
) -> BinanceAssetCharacteristics:
    return BinanceAssetCharacteristics.model_validate(
        {
            "asset_uid": asset_uid,
            "asset_unique_identifier": identifier,
            "asset_family": BINANCE_USDM_FUTURES_ASSET_FAMILY,
            "venue": "BINANCE_FUTURES",
            "market_type": "USD_M_FUTURES",
            "asset_kind": "usdm_future",
            "binance_symbol": symbol,
            "display_symbol": f"{base.split('__', 1)[0]}/USDT",
            "status": "TRADING",
            "base_asset_unique_identifier": base,
            "quote_asset_unique_identifier": USDT,
            "margin_asset_unique_identifier": USDT,
            "underlying_index_unique_identifier": f"{base.split('__', 1)[0]}/USDT__BINANCE_INDEX",
            "futures_type": BINANCE_FUTURES_TYPE,
            "pair": symbol,
            "contract_type": "PERPETUAL",
            "contract_size": "1",
            "quantity_step": "0.001",
            "execution_terms_revision": "a" * 64,
            "source_retrieved_at": NOW,
            "last_seen_at": NOW,
        }
    )


def _future_detail(asset_uid: uuid.UUID, *, contract_unit: str) -> dict[str, object]:
    return {
        "asset_uid": asset_uid,
        "kind": "PERPETUAL",
        "underlying_index_uid": uuid.uuid4(),
        "quote_unit": "USDT",
        "settlement_asset": QUOTE_UID,
        "margin_asset": QUOTE_UID,
        "settlement_model": "LINEAR",
        "settlement_method": "CASH",
        "contract_size": "1",
        "contract_unit": contract_unit,
        "expires_at": None,
    }


def test_registered_future_exposure_mapping_validates_generic_and_binance_terms() -> None:
    rows = [
        _characteristics(
            BTC_FUTURE,
            asset_uid=BTC_FUTURE_UID,
            base=BTC,
            symbol="BTCUSDT",
        ),
        _characteristics(
            ETH_FUTURE,
            asset_uid=ETH_FUTURE_UID,
            base=ETH,
            symbol="ETHUSDT",
        ),
    ]
    assets = {
        BTC_FUTURE: SimpleNamespace(uid=BTC_FUTURE_UID, asset_type="future"),
        ETH_FUTURE: SimpleNamespace(uid=ETH_FUTURE_UID, asset_type="future"),
    }
    details = {
        BTC_FUTURE_UID: _future_detail(BTC_FUTURE_UID, contract_unit="BTC"),
        ETH_FUTURE_UID: _future_detail(ETH_FUTURE_UID, contract_unit="ETH"),
    }

    mappings = select_usdm_perpetual_exposure_mappings(
        [BTC, ETH],
        valuation_quote_asset=SimpleNamespace(
            uid=QUOTE_UID,
            unique_identifier=USDT,
        ),
        characteristics_rows=rows,
        registered_assets=assets,
        future_details_by_asset_uid=details,
    )

    assert [mapping.held_asset_identifier for mapping in mappings] == [
        BTC_FUTURE,
        ETH_FUTURE,
    ]
    assert mappings[0].settlement_asset_identifier == USDT
    assert mappings[0].contract_size == 1.0


def test_exposure_mapping_rejects_sidecar_when_generic_future_is_inverse() -> None:
    row = _characteristics(
        BTC_FUTURE,
        asset_uid=BTC_FUTURE_UID,
        base=BTC,
        symbol="BTCUSDT",
    )
    detail = _future_detail(BTC_FUTURE_UID, contract_unit="BTC")
    detail["settlement_model"] = "INVERSE"

    with pytest.raises(ValueError, match="generic Future is not linear"):
        select_usdm_perpetual_exposure_mappings(
            [BTC],
            valuation_quote_asset=SimpleNamespace(
                uid=QUOTE_UID,
                unique_identifier=USDT,
            ),
            characteristics_rows=[row],
            registered_assets={
                BTC_FUTURE: SimpleNamespace(
                    uid=BTC_FUTURE_UID,
                    asset_type="future",
                )
            },
            future_details_by_asset_uid={BTC_FUTURE_UID: detail},
        )


def test_exposure_signal_preserves_timestamps_weights_and_liquidation_zeros() -> None:
    first = pd.Timestamp("2026-09-10T00:00:00Z")
    second = pd.Timestamp("2026-09-11T00:00:00Z")
    source = pd.DataFrame(
        {
            "signal_weight": [0.6, 0.4, 1.0, 0.0],
        },
        index=pd.MultiIndex.from_tuples(
            [
                (first, SOURCE_SIGNAL_UID, BTC),
                (first, SOURCE_SIGNAL_UID, ETH),
                (second, SOURCE_SIGNAL_UID, BTC),
                (second, SOURCE_SIGNAL_UID, ETH),
            ],
            names=["time_index", "signal_uid", "asset_identifier"],
        ),
    )
    mappings = [
        SimpleNamespace(
            source_currency_identifier=BTC,
            held_asset_identifier=BTC_FUTURE,
        ),
        SimpleNamespace(
            source_currency_identifier=ETH,
            held_asset_identifier=ETH_FUTURE,
        ),
    ]

    mapped = build_exposure_mapped_signal_frame(
        source,
        source_signal_uid=SOURCE_SIGNAL_UID,
        mappings=mappings,
    )

    assert mapped["signal_weight"].to_dict() == {
        (first, BTC_FUTURE): 0.6,
        (first, ETH_FUTURE): 0.4,
        (second, BTC_FUTURE): 1.0,
        (second, ETH_FUTURE): 0.0,
    }


def test_signal_matrix_preserves_full_historical_asset_scope(monkeypatch) -> None:
    from src.portfolios import signal_history

    signal_frame = pd.DataFrame(
        {"signal_weight": [1.0, 1.0, 1.0]},
        index=pd.MultiIndex.from_tuples(
            [
                (pd.Timestamp("2026-09-09T00:00:00Z"), SOURCE_SIGNAL_UID, "OLD__BINANCE"),
                (pd.Timestamp("2026-09-10T00:00:00Z"), SOURCE_SIGNAL_UID, BTC),
                (pd.Timestamp("2026-09-11T00:00:00Z"), SOURCE_SIGNAL_UID, BTC),
            ],
            names=["time_index", "signal_uid", "asset_identifier"],
        ),
    )
    monkeypatch.setattr(
        signal_history,
        "_signal_reader",
        lambda: SimpleNamespace(get_df_between_dates=lambda **_kwargs: signal_frame),
    )

    matrix = signal_history.read_signal_observation_matrix(
        signal_uid=SOURCE_SIGNAL_UID,
        observation_limit=2,
    )

    assert [asset.asset_identifier for asset in matrix.assets] == [BTC]
    assert matrix.historical_asset_identifiers == (BTC, "OLD__BINANCE")


def test_portfolio_api_does_not_expose_instrument_translation() -> None:
    common = {
        "name": "Top crypto",
        "signal_configuration_uid": "signal",
        "bars_configuration_uid": "bars",
        "rebalance_configuration_uid": "rebalance",
        "valuation_quote_asset_uid": "quote",
        "job": JobSettingsRequest(
            schedule_type="interval",
            schedule_every=1,
            schedule_period="days",
        ),
    }
    request = PortfolioCreateRequest(**common)
    assert request.initial_nav is None
    assert "exposure_type" not in PortfolioCreateRequest.model_fields

    with pytest.raises(ValueError, match="Extra inputs"):
        PortfolioCreateRequest(**common, exposure_type="usdm_perpetual")

    with_nav = PortfolioCreateRequest(**common, initial_nav=1_000_000)
    assert with_nav.initial_nav == 1_000_000


def test_portfolio_configuration_schema_is_additive_and_uid_free() -> None:
    columns = BinanceMarketCapPortfolioConfigurationTable.__table__.columns
    assert columns["exposure_type"].nullable is False
    assert columns["initial_nav"].nullable is True
    assert "funding_rate_time_index_meta_table_uid" not in columns
    assert "portfolio_event_ledger_time_index_meta_table_uid" not in columns


def test_exposure_and_nav_normalizers_fail_closed() -> None:
    assert normalize_portfolio_exposure_type("USDM_PERPETUAL") == "usdm_perpetual"
    assert normalize_initial_nav(100.0, exposure_type="usdm_perpetual") == 100.0
    with pytest.raises(ValueError, match="initial_nav is required"):
        normalize_initial_nav(None, exposure_type="usdm_perpetual")
    with pytest.raises(ValueError, match="finite and strictly positive"):
        normalize_initial_nav(float("nan"), exposure_type="spot_currency")


def test_post_backfill_funding_coverage_fails_closed(monkeypatch) -> None:
    from src.portfolios import execution

    monkeypatch.setattr(
        execution,
        "_read_funding_coverage",
        lambda _assets, start: (
            (execution.FundingCoverage(BTC_FUTURE, None, None, 0),),
            (),
        ),
    )

    with pytest.raises(ValueError, match="produced no settled events"):
        execution._require_observed_funding_coverage(
            (BTC_FUTURE,),
            start=NOW,
        )


def test_capability_endpoint_distinguishes_upstream_engine_from_job_composition() -> None:
    capabilities = portfolio_capabilities()
    assert capabilities["portfolio_exposure_is_inferred"] is True
    futures = next(
        item
        for item in capabilities["derived_universe_target_types"]
        if item["value"] == "usdm_perpetual"
    )

    assert capabilities["user_supplied_time_index_meta_table_uids"] is False
    assert futures["funding_enabled"] is True
    assert futures["requires_initial_nav"] is True
    assert futures["upstream_execution_simulation_available"] is True
    assert futures["availability"] == "available"
    assert futures["blocker"] is None


def test_api_runtime_includes_canonical_position_accounting_storages() -> None:
    model_names = {model.__name__ for model in _api_portfolio_models()}

    assert {
        "SignalWeightsStorage",
        "PortfolioWeightsStorage",
        "PortfoliosStorage",
    } <= model_names
    assert {
        "PortfolioCashFlowsStorage",
        "PortfolioEventLedgerStorage",
        "PortfolioStateStorage",
    } <= model_names
