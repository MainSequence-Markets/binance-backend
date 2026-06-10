"""Project-owned calendar helpers for Binance portfolio workflows."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Callable

from .config import (
    PORTFOLIO_CALENDAR_DISPLAY_NAME,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    PORTFOLIO_CALENDAR_SOURCE,
)

EmitFn = Callable[[str], None]


@dataclass(frozen=True)
class _CoverageBounds:
    min_date: dt.date | None
    max_date: dt.date | None
    row_count: int


@dataclass(frozen=True)
class _CalendarCoverageBounds:
    date_bounds: _CoverageBounds
    session_bounds: _CoverageBounds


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


def _coverage_bounds_cover(
    bounds: _CoverageBounds,
    *,
    valid_from: dt.date,
    valid_to: dt.date,
    expected_count: int,
) -> bool:
    return (
        bounds.min_date is not None
        and bounds.max_date is not None
        and bounds.min_date <= valid_from
        and bounds.max_date >= valid_to
        and bounds.row_count >= expected_count
    )


def _coverage_bounds_summary(bounds: _CoverageBounds) -> str:
    if bounds.row_count == 0 or bounds.min_date is None or bounds.max_date is None:
        return "0 rows"
    return f"{bounds.row_count:,} rows, {bounds.min_date} -> {bounds.max_date}"


def _operation_first_row(result: Any) -> dict[str, Any]:
    from msm.api.base import operation_result_rows

    rows = operation_result_rows(result)
    return dict(rows[0]) if rows else {}


def _aggregate_calendar_coverage(
    context: Any,
    *,
    model: Any,
    calendar_uid: str,
    valid_from: dt.date,
    valid_to: dt.date,
    session_label: str | None = None,
    is_primary: bool | None = None,
) -> _CoverageBounds:
    from sqlalchemy import func, select

    from msm.repositories.base import compile_markets_statement, execute_markets_operation

    statement = select(
        func.min(model.local_date).label("min_date"),
        func.max(model.local_date).label("max_date"),
        func.count(model.uid).label("row_count"),
    ).where(
        model.calendar_uid == calendar_uid,
        model.local_date >= valid_from,
        model.local_date <= valid_to,
    )
    if session_label not in (None, ""):
        statement = statement.where(model.session_label == str(session_label))
    if is_primary is not None:
        statement = statement.where(model.is_primary == is_primary)

    operation = compile_markets_statement(
        statement,
        context=context,
        operation="select",
        models=[model],
        access="read",
    )
    row = _operation_first_row(execute_markets_operation(operation, context=context))
    min_date = row.get("min_date")
    max_date = row.get("max_date")
    return _CoverageBounds(
        min_date=_coerce_local_date(min_date) if min_date is not None else None,
        max_date=_coerce_local_date(max_date) if max_date is not None else None,
        row_count=int(row.get("row_count") or 0),
    )


def _existing_calendar_coverage_bounds(
    context: Any,
    *,
    calendar_uid: str,
    valid_from: dt.date,
    valid_to: dt.date,
) -> _CalendarCoverageBounds:
    from msm.models import CalendarDateTable, CalendarSessionTable

    return _CalendarCoverageBounds(
        date_bounds=_aggregate_calendar_coverage(
            context,
            model=CalendarDateTable,
            calendar_uid=calendar_uid,
            valid_from=valid_from,
            valid_to=valid_to,
        ),
        session_bounds=_aggregate_calendar_coverage(
            context,
            model=CalendarSessionTable,
            calendar_uid=calendar_uid,
            valid_from=valid_from,
            valid_to=valid_to,
            session_label="regular",
            is_primary=True,
        ),
    )


def _existing_calendar_coverage(
    context: Any,
    *,
    calendar_uid: str,
    valid_from: dt.date,
    valid_to: dt.date,
) -> tuple[set[dt.date], set[dt.date]]:
    from msm.services.calendars import (
        list_calendar_date_records,
        list_calendar_session_records,
    )

    expected_count = (valid_to - valid_from).days + 1
    date_rows = list_calendar_date_records(
        context,
        calendar_uid=calendar_uid,
        start_date=valid_from,
        end_date=valid_to,
        limit=expected_count + 1,
    )
    session_rows = list_calendar_session_records(
        context,
        calendar_uid=calendar_uid,
        start_date=valid_from,
        end_date=valid_to,
        session_label="regular",
        is_primary=True,
        limit=expected_count + 1,
    )
    return (
        {_coerce_local_date(row["local_date"]) for row in date_rows},
        {_coerce_local_date(row["local_date"]) for row in session_rows},
    )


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
    runs must not rewrite the full calendar horizon.
    """

    from msm.api.calendars import Calendar, CalendarType
    from msm.bootstrap import resolve_runtime
    from msm.services.calendars import (
        build_always_open_calendar_materialization,
        materialize_calendar_rows,
    )

    runtime = resolve_runtime(
        models=["Calendar", "CalendarDate", "CalendarSession"],
        row_model_name="Crypto24x7Calendar",
    )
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
    coverage_bounds = _existing_calendar_coverage_bounds(
        runtime.context,
        calendar_uid=str(calendar.uid),
        valid_from=valid_from,
        valid_to=valid_to,
    )
    _emit(
        emit,
        "calendar coverage bounds: "
        f"dates={_coverage_bounds_summary(coverage_bounds.date_bounds)}; "
        f"sessions={_coverage_bounds_summary(coverage_bounds.session_bounds)}",
    )
    if _coverage_bounds_cover(
        coverage_bounds.date_bounds,
        valid_from=valid_from,
        valid_to=valid_to,
        expected_count=expected_count,
    ) and _coverage_bounds_cover(
        coverage_bounds.session_bounds,
        valid_from=valid_from,
        valid_to=valid_to,
        expected_count=expected_count,
    ):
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
        runtime.context,
        calendar_uid=str(calendar.uid),
        valid_from=valid_from,
        valid_to=valid_to,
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
    materialize_calendar_rows(
        runtime.context,
        _build_missing_materialization_rows(
            calendar_uid=str(calendar.uid),
            missing_dates=missing_dates,
            missing_sessions=missing_sessions,
            timezone="UTC",
            build_always_open_calendar_materialization=(
                build_always_open_calendar_materialization
            ),
        ),
    )
    return calendar


__all__ = ["ensure_crypto_24_7_calendar"]
