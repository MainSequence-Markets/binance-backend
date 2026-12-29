"""The venue catalog reader preserves caller context across concurrent requests."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from opentelemetry import baggage
from opentelemetry import context as otel_context
from opentelemetry.propagate import extract

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
CALLER_SPAN_ID = "00f067aa0ba902b7"
TRACE_HEADERS = {
    "traceparent": f"00-{TRACE_ID}-{CALLER_SPAN_ID}-01",
    "baggage": "mainsequence.advisor.person=p-17",
}


@pytest.fixture
def callers_context() -> Iterator[None]:
    """The context the request identity attaches for ``TRACE_HEADERS``, outside a request."""
    token = otel_context.attach(extract(TRACE_HEADERS))
    try:
        yield
    finally:
        otel_context.detach(token)


def test_binance_asset_reads_made_together_keep_the_callers_context(callers_context) -> None:
    """Binance is no Main Sequence release and is sent no trace; the reads' own log lines are."""
    from binance_connectors.assets.binance_instruments import read_binance_asset_records

    seen: list[object] = []

    class TradingClient:
        def catalog(self):
            seen.append(baggage.get_baggage("mainsequence.advisor.person"))
            return {}

    read_binance_asset_records(TradingClient(), ["AAPL", "MSFT", "NVDA"])

    assert seen == ["p-17"]
