"""Project-owned calendar helpers for Binance portfolio workflows."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import Any, Callable

from .config import (
    PORTFOLIO_CALENDAR_DISPLAY_NAME,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    PORTFOLIO_CALENDAR_SOURCE,
)

EmitFn = Callable[[str], None]


def _iter_local_dates(start: dt.date, end: dt.date) -> Iterable[dt.date]:
    current = start
    while current <= end:
        yield current
        current += dt.timedelta(days=1)


def _coerce_local_date(value: Any) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value))


def _calendar_window(
    calendar: Any, valid_from: dt.date, valid_to: dt.date
) -> tuple[dt.date, dt.date]:
    current_from = getattr(calendar, "valid_from", None)
    current_to = getattr(calendar, "valid_to", None)
    if current_from is None or current_to is None:
        return valid_from, valid_to
    return min(_coerce_local_date(current_from), valid_from), max(
        _coerce_local_date(current_to), valid_to
    )


def _calendar_window_needs_update(
    calendar: Any, window_from: dt.date, window_to: dt.date
) -> bool:
    current_from = getattr(calendar, "valid_from", None)
    current_to = getattr(calendar, "valid_to", None)
    if current_from is None or current_to is None:
        return True
    return (
        _coerce_local_date(current_from) != window_from
        or _coerce_local_date(current_to) != window_to
    )


def _emit(emit: EmitFn | None, line: str) -> None:
    if emit is not None:
        emit(line)


_CALENDAR_ROW_BATCH = 1_000
_PRIMARY_SESSION_LABEL = "regular"


def _calendar_row_classes() -> tuple[Any, Any, Any]:
    from msm.api.calendars import CalendarDate, CalendarEvent, CalendarSession

    return CalendarDate, CalendarSession, CalendarEvent


def _date_filters(calendar_uid: str, dates: Iterable[dt.date]) -> dict[str, Any]:
    """The calendar's rows inside the window the dates span (range bounds, not a date list)."""

    ordered = sorted(dates)
    return {
        "calendar_uid": calendar_uid,
        "local_date__gte": ordered[0],
        "local_date__lte": ordered[-1],
    }


def _session_filters(calendar_uid: str, dates: Iterable[dt.date]) -> dict[str, Any]:
    return {
        **_date_filters(calendar_uid, dates),
        "session_label": _PRIMARY_SESSION_LABEL,
        "is_primary": True,
    }


def _calendar_coverage_counts(
    *, calendar_uid: str, expected_dates: set[dt.date]
) -> tuple[int, int]:
    """How many dates of the window already have a date row and a primary session (two counts).

    ``expected_dates`` is a contiguous window, so counting inside its bounds counts exactly the
    expected dates.
    """

    if not expected_dates:
        return 0, 0
    CalendarDate, CalendarSession, _ = _calendar_row_classes()
    return (
        CalendarDate.count(**_date_filters(calendar_uid, expected_dates)),
        CalendarSession.count(**_session_filters(calendar_uid, expected_dates)),
    )


def _existing_calendar_coverage(
    *, calendar_uid: str, expected_dates: set[dt.date]
) -> tuple[set[dt.date], set[dt.date]]:
    """The expected dates that already have a date row, and those with a primary session."""

    if not expected_dates:
        return set(), set()
    CalendarDate, CalendarSession, _ = _calendar_row_classes()
    limit = len(expected_dates) + 1
    date_rows = CalendarDate.filter(limit=limit, **_date_filters(calendar_uid, expected_dates))
    session_rows = CalendarSession.filter(
        limit=limit, **_session_filters(calendar_uid, expected_dates)
    )
    return (
        {_coerce_local_date(row.local_date) for row in date_rows},
        {_coerce_local_date(row.local_date) for row in session_rows},
    )


def _upsert_in_batches(row_class: Any, rows: list[dict[str, Any]]) -> None:
    for start in range(0, len(rows), _CALENDAR_ROW_BATCH):
        row_class.upsert_many(rows[start : start + _CALENDAR_ROW_BATCH])


def _materialize_calendar_rows(rows: Any) -> None:
    """Write the missing date, session and event rows through the Markets API."""

    CalendarDate, CalendarSession, CalendarEvent = _calendar_row_classes()
    _upsert_in_batches(CalendarDate, list(rows.dates))
    _upsert_in_batches(CalendarSession, list(rows.sessions))
    _upsert_in_batches(CalendarEvent, list(getattr(rows, "events", []) or []))


def _contiguous_date_ranges(dates: set[dt.date]) -> list[tuple[dt.date, dt.date]]:
    if not dates:
        return []

    sorted_dates = sorted(dates)
    ranges: list[tuple[dt.date, dt.date]] = []
    start = previous = sorted_dates[0]
    for current in sorted_dates[1:]:
        if current == previous + dt.timedelta(days=1):
            previous = current
            continue
        ranges.append((start, previous))
        start = previous = current
    ranges.append((start, previous))
    return ranges


def _build_missing_materialization_rows(
    *,
    calendar_uid: str,
    missing_dates: set[dt.date],
    missing_sessions: set[dt.date],
    timezone: str,
    build_always_open_calendar_materialization: Any,
) -> Any:
    from msm.services.calendars import CalendarMaterializationRows

    materialization_rows = CalendarMaterializationRows(
        dates=[],
        sessions=[],
        events=[],
    )
    for start_date, end_date in _contiguous_date_ranges(
        missing_dates | missing_sessions
    ):
        rows = build_always_open_calendar_materialization(
            calendar_uid=calendar_uid,
            start_date=start_date,
            end_date=end_date,
            timezone=timezone,
        )
        materialization_rows.dates.extend(
            row
            for row in rows.dates
            if _coerce_local_date(row["local_date"]) in missing_dates
        )
        materialization_rows.sessions.extend(
            row
            for row in rows.sessions
            if _coerce_local_date(row["local_date"]) in missing_sessions
        )
        materialization_rows.events.extend(
            row
            for row in getattr(rows, "events", [])
            if _coerce_local_date(row["event_date"]) in missing_dates
        )
    return materialization_rows


def ensure_crypto_24_7_calendar(
    *,
    valid_from: dt.date,
    valid_to: dt.date,
    emit: EmitFn | None = None,
) -> Any:
    """Return the project crypto calendar, creating/materializing only missing rows.

    Mirrors the ms-markets calendar materialization example: the identity is a
    normal ``Calendar`` row and the date/session rows are generated with the
    always-open calendar service. Existing coverage is reused; repeated example
    runs must not rewrite the full calendar horizon. Every read and write is a
    set-based row call on the Markets API (ms-markets ADR 0047): two counts when
    the horizon is covered, two reads and batched ``upsert_many`` calls when not.
    """

    from msm.api.calendars import Calendar, CalendarType
    from msm.services.calendars import build_always_open_calendar_materialization

    calendar = Calendar.get_by_unique_identifier(PORTFOLIO_CALENDAR_IDENTIFIER)
    if calendar is None:
        calendar = Calendar.upsert(
            unique_identifier=PORTFOLIO_CALENDAR_IDENTIFIER,
            display_name=PORTFOLIO_CALENDAR_DISPLAY_NAME,
            calendar_type=CalendarType.TRADING,
            timezone="UTC",
            source="user",
            source_identifier=PORTFOLIO_CALENDAR_SOURCE,
            valid_from=valid_from,
            valid_to=valid_to,
            metadata_json={
                "project": "binance-connectors",
                "source": "market_cap_portfolio",
            },
        )
    else:
        window_from, window_to = _calendar_window(calendar, valid_from, valid_to)
        if _calendar_window_needs_update(calendar, window_from, window_to):
            calendar = Calendar.upsert(
                unique_identifier=PORTFOLIO_CALENDAR_IDENTIFIER,
                display_name=getattr(
                    calendar, "display_name", PORTFOLIO_CALENDAR_DISPLAY_NAME
                ),
                calendar_type=getattr(calendar, "calendar_type", CalendarType.TRADING),
                timezone=getattr(calendar, "timezone", "UTC"),
                source=getattr(calendar, "source", "user"),
                source_identifier=getattr(
                    calendar, "source_identifier", PORTFOLIO_CALENDAR_SOURCE
                ),
                valid_from=window_from,
                valid_to=window_to,
                metadata_json=getattr(calendar, "metadata_json", None),
            )

    expected_dates = set(_iter_local_dates(valid_from, valid_to))
    expected_count = len(expected_dates)
    calendar_uid = str(calendar.uid)
    date_count, session_count = _calendar_coverage_counts(
        calendar_uid=calendar_uid, expected_dates=expected_dates
    )
    _emit(
        emit,
        f"calendar coverage: {date_count:,}/{expected_count:,} dates, "
        f"{session_count:,}/{expected_count:,} sessions for {valid_from} -> {valid_to}",
    )
    if date_count >= expected_count and session_count >= expected_count:
        _emit(
            emit,
            f"calendar {PORTFOLIO_CALENDAR_IDENTIFIER} already covers "
            f"{valid_from} -> {valid_to}; skipping materialization",
        )
        return calendar

    _emit(
        emit,
        f"calendar {PORTFOLIO_CALENDAR_IDENTIFIER} coverage incomplete; "
        "checking exact missing dates/sessions",
    )
    covered_dates, covered_sessions = _existing_calendar_coverage(
        calendar_uid=calendar_uid, expected_dates=expected_dates
    )
    missing_dates = expected_dates - covered_dates
    missing_sessions = expected_dates - covered_sessions
    if not missing_dates and not missing_sessions:
        _emit(
            emit,
            f"calendar {PORTFOLIO_CALENDAR_IDENTIFIER} exact scan found full coverage; "
            "skipping materialization",
        )
        return calendar

    _emit(
        emit,
        f"calendar materializing missing rows: {len(missing_dates):,} dates, "
        f"{len(missing_sessions):,} sessions",
    )
    _materialize_calendar_rows(
        _build_missing_materialization_rows(
            calendar_uid=calendar_uid,
            missing_dates=missing_dates,
            missing_sessions=missing_sessions,
            timezone="UTC",
            build_always_open_calendar_materialization=(
                build_always_open_calendar_materialization
            ),
        )
    )
    return calendar


__all__ = ["ensure_crypto_24_7_calendar"]
