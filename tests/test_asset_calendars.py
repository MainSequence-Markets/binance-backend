"""Every Binance asset is linked to the trading calendar of its class (ADR 0026)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from binance_connectors.assets.binance_asset_details import (
    ASSET_TYPE_BY_BINANCE_CLASS,
    TRADING_CALENDAR_BY_BINANCE_CLASS,
    build_binance_unique_identifier,
    trading_calendar_from_binance_class,
)
from binance_connectors.assets.calendars import ensure_trading_calendar
from binance_connectors.operations import asset_calendars

BTC_ID = uuid.UUID("33333333-3333-4333-8333-333333333333")
BTC = build_binance_unique_identifier(BTC_ID)


def test_every_binance_class_the_connector_registers_has_a_trading_calendar() -> None:
    assert set(TRADING_CALENDAR_BY_BINANCE_CLASS) == set(ASSET_TYPE_BY_BINANCE_CLASS)
    assert trading_calendar_from_binance_class("CRYPTO_PERP") == "CRYPTO_24_7"
    assert trading_calendar_from_binance_class("crypto") == "CRYPTO_24_7"
    with pytest.raises(ValueError, match="Unsupported Binance asset_class"):
        trading_calendar_from_binance_class("fx")


def test_linker_uses_the_crypto_calendar_for_perpetuals():
    asset_calendar = Mock()
    asset_calendar.unlinked_assets.return_value = [SimpleNamespace(unique_identifier=BTC)]
    asset_calendar.link_many.return_value = SimpleNamespace(linked=[BTC], kept=[], unknown=[])
    with (
        patch(
            "binance_connectors.runtime.start_markets_engine",
            return_value=SimpleNamespace(context="context"),
        ),
        patch("msm.repositories.base.compile_markets_statement"),
        patch(
            "msm.repositories.base.execute_markets_operation",
            return_value=[{"binance_asset_id": BTC_ID, "asset_class": "crypto_perp"}],
        ),
        patch("msm.api.assets.AssetCalendar", asset_calendar),
        patch("binance_connectors.assets.calendars.ensure_trading_calendars_stored"),
    ):
        asset_calendars.link_binance_asset_calendars(execute=True)
    asset_calendar.link_many.assert_called_once_with(
        [BTC], calendar_identifier="CRYPTO_24_7", relink=False
    )


def _stored_calendars(*stored: str) -> Mock:
    calendar = Mock()
    calendar.filter.side_effect = lambda *, unique_identifier__in, limit: [
        SimpleNamespace(unique_identifier=key) for key in stored if key in unique_identifier__in
    ][:limit]
    calendar.create_from_pandas_calendar.side_effect = lambda source, key, **kwargs: (
        SimpleNamespace(unique_identifier=key, source=source, **kwargs)
    )
    return calendar


def test_a_missing_exchange_calendar_is_stored_from_the_library_calendar_of_its_name() -> None:
    from msm.api.calendars import CalendarType

    calendar = _stored_calendars()
    with patch("msm.api.calendars.Calendar", calendar):
        ensure_trading_calendar("CRYPTO_24_7")

    calendar.create_from_pandas_calendar.assert_called_once_with(
        "24/7",
        "CRYPTO_24_7",
        display_name="CRYPTO_24_7 always-open sessions",
        calendar_type=CalendarType.TRADING,
    )


@pytest.mark.parametrize("key", ["CRYPTO_24_7", "24/7"])
def test_a_missing_always_open_calendar_is_stored_from_the_library_24_7_calendar(key) -> None:
    from msm.api.calendars import CalendarType

    calendar = _stored_calendars()
    with patch("msm.api.calendars.Calendar", calendar):
        ensure_trading_calendar(key)

    calendar.create_from_pandas_calendar.assert_called_once_with(
        "24/7",
        key,
        display_name=f"{key} always-open sessions",
        calendar_type=CalendarType.TRADING,
    )


def test_every_class_calendar_the_connector_names_is_one_the_library_can_store() -> None:
    import pandas_market_calendars

    for key in set(TRADING_CALENDAR_BY_BINANCE_CLASS.values()):
        source = "24/7" if key == "CRYPTO_24_7" else key
        assert pandas_market_calendars.get_calendar(source).name
