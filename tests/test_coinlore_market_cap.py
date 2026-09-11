from __future__ import annotations

from decimal import Decimal

import pytest

from src.universes.coinlore import fetch_coinlore_market_caps, parse_coinlore_record


def test_coinlore_record_uses_decimal_and_rejects_invalid_market_cap() -> None:
    record = parse_coinlore_record(
        {"id": "90", "symbol": "btc", "name": "Bitcoin", "rank": "1", "market_cap_usd": "1.25"}
    )
    assert record.symbol == "BTC"
    assert record.market_cap == Decimal("1.25")
    with pytest.raises(ValueError, match="invalid"):
        parse_coinlore_record(
            {"id": "x", "symbol": "X", "name": "X", "rank": "1", "market_cap_usd": "NaN"}
        )
    with pytest.raises(ValueError, match="invalid"):
        parse_coinlore_record(
            {"id": "x", "symbol": "X", "name": "X", "rank": "1", "market_cap_usd": "-1"}
        )


def test_coinlore_fetch_is_bounded_paged_and_rate_limited() -> None:
    calls: list[str] = []
    sleeps: list[float] = []

    def fetcher(url: str, *, source_name: str):
        calls.append(url)
        start = 0 if "start=0" in url else 2
        return {
            "data": [
                {
                    "id": str(start + index),
                    "symbol": f"C{start + index}",
                    "name": f"Coin {start + index}",
                    "rank": str(start + index + 1),
                    "market_cap_usd": str(100 - start - index),
                }
                for index in range(2)
            ]
        }

    rows, rejected = fetch_coinlore_market_caps(
        top_n=2,
        page_size=2,
        max_pages=2,
        request_interval_seconds=1.0,
        fetcher=fetcher,
        sleeper=sleeps.append,
    )

    assert len(calls) == 2
    assert "limit=2" in calls[0]
    assert sleeps == [1.0]
    assert len(rows) == 4
    assert rejected == []


def test_coinlore_fetch_uses_bounded_shared_retries() -> None:
    attempts = 0
    sleeps: list[float] = []

    def fetcher(_url: str, *, source_name: str):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RuntimeError("temporary")
        return {
            "data": [
                {
                    "id": "1",
                    "symbol": "BTC",
                    "name": "Bitcoin",
                    "rank": "1",
                    "market_cap_usd": "10",
                }
            ]
        }

    rows, rejected = fetch_coinlore_market_caps(
        top_n=1,
        max_retries=2,
        request_interval_seconds=1.0,
        fetcher=fetcher,
        sleeper=sleeps.append,
    )

    assert attempts == 3
    assert sleeps == [1.0, 1.0]
    assert [row.symbol for row in rows] == ["BTC"]
    assert rejected == []
