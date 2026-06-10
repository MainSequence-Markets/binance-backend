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
        from src.portfolios import calendar as calendar_module

        ensure_crypto_24_7_calendar = calendar_module.ensure_crypto_24_7_calendar

        calls: dict[str, object] = {}
        runtime = types.SimpleNamespace(context="runtime-context")

        bootstrap_module = types.ModuleType("msm.bootstrap")

        def resolve_runtime(**kwargs):
            calls["resolve_runtime"] = kwargs
            return runtime

        bootstrap_module.resolve_runtime = resolve_runtime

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

        calendars_module.Calendar = FakeCalendar
        calendars_module.CalendarType = FakeCalendarType

        services_module = types.ModuleType("msm.services.calendars")
        services_module.CalendarMaterializationRows = FakeCalendarRows

        def list_calendar_date_records(context, **kwargs):
            calls["list_dates"] = (context, kwargs)
            return existing_dates

        def list_calendar_session_records(context, **kwargs):
            calls["list_sessions"] = (context, kwargs)
            return existing_sessions

        def build_always_open_calendar_materialization(**kwargs):
            calls.setdefault("build_rows", []).append(kwargs)
            return _rows(kwargs["start_date"], kwargs["end_date"])

        def materialize_calendar_rows(context, materialization_rows):
            calls["materialize"] = (context, materialization_rows)
            return {"dates": [], "sessions": []}

        services_module.list_calendar_date_records = list_calendar_date_records
        services_module.list_calendar_session_records = list_calendar_session_records
        services_module.build_always_open_calendar_materialization = (
            build_always_open_calendar_materialization
        )
        services_module.materialize_calendar_rows = materialize_calendar_rows

        def coverage_bounds(rows: list[dict]) -> object:
            dates = [calendar_module._coerce_local_date(row["local_date"]) for row in rows]
            if not dates:
                return calendar_module._CoverageBounds(
                    min_date=None,
                    max_date=None,
                    row_count=0,
                )
            return calendar_module._CoverageBounds(
                min_date=min(dates),
                max_date=max(dates),
                row_count=len(dates),
            )

        def existing_calendar_coverage_bounds(context, **kwargs):
            calls["coverage_bounds"] = (context, kwargs)
            return calendar_module._CalendarCoverageBounds(
                date_bounds=coverage_bounds(existing_dates),
                session_bounds=coverage_bounds(existing_sessions),
            )

        with patch.dict(
            sys.modules,
            {
                "msm.bootstrap": bootstrap_module,
                "msm.api.calendars": calendars_module,
                "msm.services.calendars": services_module,
            },
        ), patch.object(
            calendar_module,
            "_existing_calendar_coverage_bounds",
            side_effect=existing_calendar_coverage_bounds,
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
        self.assertEqual(
            calls["resolve_runtime"]["models"],
            ["Calendar", "CalendarDate", "CalendarSession"],
        )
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
        self.assertEqual(len(calls["materialize"][1].dates), 3)
        self.assertEqual(len(calls["materialize"][1].sessions), 3)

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
        self.assertIn("coverage_bounds", calls)
        self.assertNotIn("list_dates", calls)
        self.assertNotIn("list_sessions", calls)
        self.assertNotIn("build_rows", calls)
        self.assertNotIn("materialize", calls)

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
        materialized = calls["materialize"][1]
        self.assertEqual(
            [row["local_date"] for row in materialized.dates],
            [dt.date(2026, 1, 2), dt.date(2026, 1, 3)],
        )
        self.assertEqual(
            [row["local_date"] for row in materialized.sessions],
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
        materialized = calls["materialize"][1]
        self.assertEqual(
            [row["local_date"] for row in materialized.dates],
            [dt.date(2026, 1, 2), dt.date(2026, 1, 4)],
        )
        self.assertEqual(
            [row["local_date"] for row in materialized.sessions],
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
