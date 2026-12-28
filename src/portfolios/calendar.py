"""The stored trading calendar of this connector's Assets and portfolios."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .config import (
    PORTFOLIO_CALENDAR_DISPLAY_NAME,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    PORTFOLIO_CALENDAR_SOURCE,
)


def ensure_crypto_24_7_calendar() -> Any:
    """Return the stored ``CRYPTO_24_7`` calendar, writing it once when it is missing.

    A stored calendar is session rules and exceptions, not one row per date, so nothing extends it
    as time passes. An existing one is never written again.
    """

    from msm.api.calendars import Calendar, CalendarType

    stored = Calendar.filter(unique_identifier__in=[PORTFOLIO_CALENDAR_IDENTIFIER], limit=1)
    if stored:
        return stored[0]
    return Calendar.create_from_pandas_calendar(
        PORTFOLIO_CALENDAR_SOURCE,
        PORTFOLIO_CALENDAR_IDENTIFIER,
        display_name=PORTFOLIO_CALENDAR_DISPLAY_NAME,
        calendar_type=CalendarType.TRADING,
    )


def link_assets_to_crypto_24_7_calendar(asset_identifiers: Sequence[str]) -> Any:
    """Give each instrument with price bars its trading calendar, in one Markets API call.

    ms-markets refuses to interpolate the prices of an Asset without one. An Asset already linked,
    to this calendar or another, is left as it is. Returns ``None`` when there is nothing to link.
    """

    from msm.api.assets import AssetCalendar

    identifiers = sorted({str(value) for value in asset_identifiers})
    if not identifiers:
        return None
    ensure_crypto_24_7_calendar()
    return AssetCalendar.link_many(
        identifiers, calendar_identifier=PORTFOLIO_CALENDAR_IDENTIFIER, relink=False
    )


__all__ = ["ensure_crypto_24_7_calendar", "link_assets_to_crypto_24_7_calendar"]
