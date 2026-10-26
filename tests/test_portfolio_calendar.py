from __future__ import annotations

import datetime as dt
import sys
import types
import unittest
from dataclasses import dataclass, field
from unittest.mock import patch


@dataclass
class FakeCalendarRows:
    dates: list[dict] = field(default_factory=list)
    sessions: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)


def _rows(start: dt.date, end: dt.date) -> FakeCalendarRows:
    dates: list[dict] = []
    sessions: list[dict] = []
    current = start
    while current <= end:
        dates.append({"local_date": current, "kind": "date"})
        sessions.append({"local_date": current, "kind": "session"})
        current += dt.timedelta(days=1)
    return FakeCalendarRows(dates=dates, sessions=sessions)


class PortfolioCalendarTests(unittest.TestCase):
    def _run_with_fake_modules(
        self,
        *,
        calendar,
        existing_dates: list[dict],
        existing_sessions: list[dict],
        valid_from: dt.date = dt.date(2026, 1, 1),
        valid_to: dt.date = dt.date(2026, 1, 3),
    ):
        """Run the helper against row-class fakes: every read and write is a Markets row call."""

        from src.portfolios import calendar as calendar_module

        ensure_crypto_24_7_calendar = calendar_module.ensure_crypto_24_7_calendar

        calls: dict[str, object] = {}

        calendars_module = types.ModuleType("msm.api.calendars")

        class FakeCalendarType:
            TRADING = "TRADING"

        class FakeCalendar:
            @staticmethod
            def get_by_unique_identifier(unique_identifier):
                calls["lookup"] = unique_identifier
                return calendar

            @staticmethod
            def upsert(**kwargs):
                calls.setdefault("upserts", []).append(kwargs)
                return types.SimpleNamespace(
                    uid="calendar-uid",
                    unique_identifier=kwargs["unique_identifier"],
                    display_name=kwargs["display_name"],
                    calendar_type=kwargs["calendar_type"],
                    timezone=kwargs["timezone"],
                    source=kwargs["source"],
                    source_identifier=kwargs["source_identifier"],
                    valid_from=kwargs["valid_from"],
                    valid_to=kwargs["valid_to"],
                    metadata_json=kwargs["metadata_json"],
                )

        def row_class(name: str, existing: list[dict]):
            class FakeRows:
                @staticmethod
                def _in_window(row, filters):
                    # The coverage reads are range-bounded; a date list would be rejected.
                    assert "local_date__in" not in filters
                    return (
                        filters["local_date__gte"]
                        <= row["local_date"]
                        <= filters["local_date__lte"]
                    )

                @staticmethod
                def count(**filters):
                    calls.setdefault("coverage_counts", []).append((name, filters))
                    return sum(1 for row in existing if FakeRows._in_window(row, filters))

                @staticmethod
                def filter(*, limit, **filters):
                    calls[f"list_{name}"] = filters
                    return [
                        types.SimpleNamespace(**row)
                        for row in existing
                        if FakeRows._in_window(row, filters)
                    ][:limit]

                @staticmethod
                def upsert_many(rows):
                    calls.setdefault(f"materialized_{name}", []).extend(rows)
                    return []

            return FakeRows

        calendars_module.Calendar = FakeCalendar
        calendars_module.CalendarType = FakeCalendarType
        calendars_module.CalendarDate = row_class("dates", existing_dates)
        calendars_module.CalendarSession = row_class("sessions", existing_sessions)
        calendars_module.CalendarEvent = row_class("events", [])

        services_module = types.ModuleType("msm.services.calendars")
        services_module.CalendarMaterializationRows = FakeCalendarRows

        def build_always_open_calendar_materialization(**kwargs):
            calls.setdefault("build_rows", []).append(kwargs)
            return _rows(kwargs["start_date"], kwargs["end_date"])

        services_module.build_always_open_calendar_materialization = (
            build_always_open_calendar_materialization
        )

        with patch.dict(
            sys.modules,
            {
                "msm.api.calendars": calendars_module,
                "msm.services.calendars": services_module,
            },
        ):
            result = ensure_crypto_24_7_calendar(
                valid_from=valid_from,
                valid_to=valid_to,
            )

        return result, calls

    def test_missing_crypto_calendar_is_created_and_materialized(self) -> None:
        from src.portfolios.config import (
            PORTFOLIO_CALENDAR_DISPLAY_NAME,
            PORTFOLIO_CALENDAR_IDENTIFIER,
            PORTFOLIO_CALENDAR_SOURCE,
        )

        result, calls = self._run_with_fake_modules(
            calendar=None,
            existing_dates=[],
            existing_sessions=[],
        )

        self.assertEqual(result.unique_identifier, PORTFOLIO_CALENDAR_IDENTIFIER)
        self.assertEqual(calls["lookup"], PORTFOLIO_CALENDAR_IDENTIFIER)
        self.assertEqual(
            calls["upserts"][0],
            {
                "unique_identifier": PORTFOLIO_CALENDAR_IDENTIFIER,
                "display_name": PORTFOLIO_CALENDAR_DISPLAY_NAME,
                "calendar_type": "TRADING",
                "timezone": "UTC",
                "source": "user",
                "source_identifier": PORTFOLIO_CALENDAR_SOURCE,
                "valid_from": dt.date(2026, 1, 1),
                "valid_to": dt.date(2026, 1, 3),
                "metadata_json": {
                    "project": "binance-connectors",
                    "source": "market_cap_portfolio",
                },
            },
        )
        self.assertEqual(
            calls["build_rows"],
            [
                {
                    "calendar_uid": "calendar-uid",
                    "start_date": dt.date(2026, 1, 1),
                    "end_date": dt.date(2026, 1, 3),
                    "timezone": "UTC",
                }
            ],
        )
        self.assertEqual(len(calls["materialized_dates"]), 3)
        self.assertEqual(len(calls["materialized_sessions"]), 3)
        self.assertEqual(
            [name for name, _filters in calls["coverage_counts"]], ["dates", "sessions"]
        )
        session_filters = calls["coverage_counts"][1][1]
        self.assertEqual(
            (session_filters["session_label"], session_filters["is_primary"]), ("regular", True)
        )
        for _name, filters in calls["coverage_counts"]:
            self.assertEqual(
                (filters["local_date__gte"], filters["local_date__lte"]),
                (dt.date(2026, 1, 1), dt.date(2026, 1, 3)),
            )

    def test_existing_crypto_calendar_with_full_coverage_is_reused_without_materialization(
        self,
    ) -> None:
        from src.portfolios.config import PORTFOLIO_CALENDAR_IDENTIFIER

        calendar = types.SimpleNamespace(
            uid="existing-calendar-uid",
            unique_identifier=PORTFOLIO_CALENDAR_IDENTIFIER,
            valid_from=dt.date(2026, 1, 1),
            valid_to=dt.date(2026, 1, 3),
        )
        coverage = [
            {"local_date": d}
            for d in _date_range(dt.date(2026, 1, 1), dt.date(2026, 1, 3))
        ]

        result, calls = self._run_with_fake_modules(
            calendar=calendar,
            existing_dates=coverage,
            existing_sessions=coverage,
        )

        self.assertIs(result, calendar)
        self.assertNotIn("upserts", calls)
        self.assertEqual(len(calls["coverage_counts"]), 2)
        self.assertNotIn("list_dates", calls)
        self.assertNotIn("list_sessions", calls)
        self.assertNotIn("build_rows", calls)
        self.assertNotIn("materialized_dates", calls)
        self.assertNotIn("materialized_sessions", calls)

    def test_existing_crypto_calendar_materializes_only_missing_dates_and_sessions(
        self,
    ) -> None:
        from src.portfolios.config import PORTFOLIO_CALENDAR_IDENTIFIER

        calendar = types.SimpleNamespace(
            uid="existing-calendar-uid",
            unique_identifier=PORTFOLIO_CALENDAR_IDENTIFIER,
            valid_from=dt.date(2026, 1, 1),
            valid_to=dt.date(2026, 1, 3),
        )

        _result, calls = self._run_with_fake_modules(
            calendar=calendar,
            existing_dates=[{"local_date": dt.date(2026, 1, 1)}],
            existing_sessions=[
                {"local_date": dt.date(2026, 1, 1)},
                {"local_date": dt.date(2026, 1, 2)},
            ],
        )

        self.assertEqual(
            calls["build_rows"],
            [
                {
                    "calendar_uid": "existing-calendar-uid",
                    "start_date": dt.date(2026, 1, 2),
                    "end_date": dt.date(2026, 1, 3),
                    "timezone": "UTC",
                }
            ],
        )
        self.assertEqual(
            [row["local_date"] for row in calls["materialized_dates"]],
            [dt.date(2026, 1, 2), dt.date(2026, 1, 3)],
        )
        self.assertEqual(
            [row["local_date"] for row in calls["materialized_sessions"]],
            [dt.date(2026, 1, 3)],
        )

    def test_existing_crypto_calendar_builds_only_contiguous_missing_ranges(
        self,
    ) -> None:
        from src.portfolios.config import PORTFOLIO_CALENDAR_IDENTIFIER

        calendar = types.SimpleNamespace(
            uid="existing-calendar-uid",
            unique_identifier=PORTFOLIO_CALENDAR_IDENTIFIER,
            valid_from=dt.date(2026, 1, 1),
            valid_to=dt.date(2026, 1, 5),
        )

        covered = [
            {"local_date": dt.date(2026, 1, 1)},
            {"local_date": dt.date(2026, 1, 3)},
            {"local_date": dt.date(2026, 1, 5)},
        ]
        _result, calls = self._run_with_fake_modules(
            calendar=calendar,
            existing_dates=covered,
            existing_sessions=covered,
            valid_from=dt.date(2026, 1, 1),
            valid_to=dt.date(2026, 1, 5),
        )

        self.assertEqual(
            calls["build_rows"],
            [
                {
                    "calendar_uid": "existing-calendar-uid",
                    "start_date": dt.date(2026, 1, 2),
                    "end_date": dt.date(2026, 1, 2),
                    "timezone": "UTC",
                },
                {
                    "calendar_uid": "existing-calendar-uid",
                    "start_date": dt.date(2026, 1, 4),
                    "end_date": dt.date(2026, 1, 4),
                    "timezone": "UTC",
                },
            ],
        )
        self.assertEqual(
            [row["local_date"] for row in calls["materialized_dates"]],
            [dt.date(2026, 1, 2), dt.date(2026, 1, 4)],
        )
        self.assertEqual(
            [row["local_date"] for row in calls["materialized_sessions"]],
            [dt.date(2026, 1, 2), dt.date(2026, 1, 4)],
        )


def _date_range(start: dt.date, end: dt.date) -> list[dt.date]:
    dates: list[dt.date] = []
    current = start
    while current <= end:
        dates.append(current)
        current += dt.timedelta(days=1)
    return dates


if __name__ == "__main__":
    unittest.main()
