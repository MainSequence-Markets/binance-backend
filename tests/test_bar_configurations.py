from __future__ import annotations

from types import SimpleNamespace

import pytest
from api.app.portfolio_schemas import (
    BarConfigurationCreateRequest,
    PortfolioCreateRequest,
    SignalJobCreateRequest,
)
from pydantic import ValidationError

from src.market_data.configurations import (
    BinanceBarsConfigurationTable,
    _profile,
)


def test_bar_configuration_is_a_domain_profile_not_a_table_uid() -> None:
    request = BarConfigurationCreateRequest(name="Daily Binance bars")

    assert request.model_dump() == {
        "name": "Daily Binance bars",
        "description": None,
        "enabled": True,
        "bar_kind": "trade_time",
        "frequency_id": "1d",
    }
    assert not any("meta_table_uid" in field for field in request.__class__.model_fields)
    assert not any(
        "meta_table_uid" in column.name
        for column in BinanceBarsConfigurationTable.__table__.columns
    )


def test_phase_one_bar_profile_is_explicit() -> None:
    assert _profile(bar_kind="trade_time", frequency_id="1d") == ("trade_time", "1d")
    with pytest.raises(ValueError, match="bar_kind"):
        _profile(bar_kind="kline", frequency_id="1d")
    with pytest.raises(ValueError, match="frequency_id"):
        _profile(bar_kind="trade_time", frequency_id="1h")


def test_signal_and_portfolio_requests_reject_raw_metatable_uids() -> None:
    job = {
        "schedule_type": "interval",
        "schedule_every": 1,
        "schedule_period": "days",
    }
    with pytest.raises(ValidationError):
        SignalJobCreateRequest.model_validate(
            {
                "name": "Signal",
                "derived_universe_uid": "derived-universe",
                "market_cap_time_index_meta_table_uid": "table",
                "job": job,
            }
        )
    with pytest.raises(ValidationError):
        PortfolioCreateRequest.model_validate(
            {
                "name": "Portfolio",
                "signal_configuration_uid": "signal",
                "bars_configuration_uid": "bars",
                "source_bars_time_index_meta_table_uid": "table",
                "rebalance_configuration_uid": "rebalance",
                "valuation_quote_asset_uid": "quote",
                "job": job,
            }
        )


def test_bar_resolution_uses_storage_profile_not_request_uid(monkeypatch) -> None:
    from src.market_data import configurations

    row = SimpleNamespace(
        uid="bars-config",
        enabled=True,
        bar_kind="trade_time",
        frequency_id="1d",
    )
    storage = SimpleNamespace(
        get_time_index_meta_table=lambda: SimpleNamespace(
            uid="internal-table",
            identifier="binance-connectors.binance_1d_trade_bars",
        )
    )
    monkeypatch.setattr(configurations, "get_bar_configuration", lambda _uid: row)
    monkeypatch.setattr(
        "src.data_nodes.binance_bars_storage.trade_time_bars_storage",
        lambda frequency_id: storage,
    )

    resolved = configurations.resolve_bar_configuration("bars-config")

    assert resolved.configuration is row
    assert resolved.storage is storage
    assert resolved.time_index_meta_table.uid == "internal-table"
