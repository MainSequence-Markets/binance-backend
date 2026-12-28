"""The stored trading calendar and the Assets linked to it.

A calendar is session rules and exceptions (ms-markets ADR 0055): it is written once and nothing
extends it. The Markets row classes are replaced by recording fakes.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.portfolios import calendar as calendar_module
from src.portfolios.config import (
    PORTFOLIO_CALENDAR_DISPLAY_NAME,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    PORTFOLIO_CALENDAR_SOURCE,
)

STORED = SimpleNamespace(uid="calendar-uid", unique_identifier=PORTFOLIO_CALENDAR_IDENTIFIER)


@pytest.fixture
def markets_calls(monkeypatch) -> list[tuple[str, Any]]:
    from msm.api.assets import AssetCalendar
    from msm.api.calendars import Calendar

    calls: list[tuple[str, Any]] = []
    stored: list[Any] = []

    def calendar_filter(cls, **kwargs):
        calls.append(("filter", kwargs))
        return list(stored)

    def create(cls, *args, **kwargs):
        calls.append(("create", (args, kwargs)))
        stored.append(STORED)
        return STORED

    def link_many(cls, identifiers, **kwargs):
        calls.append(("link_many", (list(identifiers), kwargs)))
        return "linked"

    monkeypatch.setattr(Calendar, "filter", classmethod(calendar_filter))
    monkeypatch.setattr(Calendar, "create_from_pandas_calendar", classmethod(create))
    monkeypatch.setattr(AssetCalendar, "link_many", classmethod(link_many))
    return calls


def test_a_missing_calendar_is_written_once_from_its_rules(markets_calls) -> None:
    from msm.api.calendars import CalendarType

    assert calendar_module.ensure_crypto_24_7_calendar() is STORED
    assert calendar_module.ensure_crypto_24_7_calendar() is STORED

    lookup = ("filter", {"unique_identifier__in": [PORTFOLIO_CALENDAR_IDENTIFIER], "limit": 1})
    assert markets_calls == [
        lookup,
        (
            "create",
            (
                (PORTFOLIO_CALENDAR_SOURCE, PORTFOLIO_CALENDAR_IDENTIFIER),
                {
                    "display_name": PORTFOLIO_CALENDAR_DISPLAY_NAME,
                    "calendar_type": CalendarType.TRADING,
                },
            ),
        ),
        # The second call finds it and writes nothing.
        lookup,
    ]


def test_instruments_are_linked_in_one_call_that_keeps_existing_links(markets_calls) -> None:
    answer = calendar_module.link_assets_to_crypto_24_7_calendar(
        ["ETH/USDT__BINANCE", "BTC/USDT__BINANCE", "ETH/USDT__BINANCE"]
    )

    assert answer == "linked"
    assert [call for call in markets_calls if call[0] == "link_many"] == [
        (
            "link_many",
            (
                ["BTC/USDT__BINANCE", "ETH/USDT__BINANCE"],
                {"calendar_identifier": PORTFOLIO_CALENDAR_IDENTIFIER, "relink": False},
            ),
        )
    ]


def test_nothing_to_link_makes_no_markets_call(markets_calls) -> None:
    assert calendar_module.link_assets_to_crypto_24_7_calendar([]) is None
    assert markets_calls == []
