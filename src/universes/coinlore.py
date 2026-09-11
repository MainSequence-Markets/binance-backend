"""CoinLore adapter for current base-currency market-cap observations."""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

from src.http_utils import fetch_json, fetch_json_with_retry

COINLORE_TICKERS_URL = "https://api.coinlore.net/api/tickers/"
COINLORE_PAGE_SIZE = 100
COINLORE_MAX_PAGES = 20
COINLORE_REQUEST_INTERVAL_SECONDS = 1.0
COINLORE_MAX_RETRIES = 2
_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{1,20}$")


@dataclass(frozen=True, slots=True)
class CoinLoreMarketCapRecord:
    provider_id: str
    symbol: str
    name: str
    rank: int
    market_cap: Decimal

    def summary(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "symbol": self.symbol,
            "name": self.name,
            "rank": self.rank,
            "market_cap": str(self.market_cap),
        }


def _parse_decimal(value: Any, *, field: str, provider_id: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"CoinLore {provider_id} has malformed {field}.") from exc
    if not parsed.is_finite() or parsed < 0:
        raise ValueError(f"CoinLore {provider_id} has invalid {field}.")
    return parsed


def parse_coinlore_record(payload: dict[str, Any]) -> CoinLoreMarketCapRecord:
    provider_id = str(payload.get("id") or "").strip()
    symbol = str(payload.get("symbol") or "").strip().upper()
    name = str(payload.get("name") or "").strip()
    if not provider_id:
        raise ValueError("CoinLore record is missing id.")
    if not _SYMBOL_PATTERN.fullmatch(symbol):
        raise ValueError(f"CoinLore {provider_id} has invalid symbol {symbol!r}.")
    try:
        rank = int(payload.get("rank"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"CoinLore {provider_id} has malformed rank.") from exc
    if rank <= 0:
        raise ValueError(f"CoinLore {provider_id} has invalid rank.")
    return CoinLoreMarketCapRecord(
        provider_id=provider_id,
        symbol=symbol,
        name=name or symbol,
        rank=rank,
        market_cap=_parse_decimal(
            payload.get("market_cap_usd"), field="market_cap_usd", provider_id=provider_id
        ),
    )


def fetch_coinlore_market_caps(
    *,
    top_n: int,
    page_size: int = COINLORE_PAGE_SIZE,
    max_pages: int = COINLORE_MAX_PAGES,
    request_interval_seconds: float = COINLORE_REQUEST_INTERVAL_SECONDS,
    max_retries: int = COINLORE_MAX_RETRIES,
    fetcher: Callable[..., dict[str, Any]] = fetch_json,
    sleeper: Callable[[float], None] = time.sleep,
) -> tuple[list[CoinLoreMarketCapRecord], list[dict[str, Any]]]:
    """Fetch a bounded ranked scan, returning valid rows plus rejected-row diagnostics."""
    if top_n <= 0:
        raise ValueError("top_n must be positive.")
    if page_size <= 0 or page_size > COINLORE_PAGE_SIZE:
        raise ValueError("CoinLore page_size must be between 1 and 100.")
    if max_pages <= 0:
        raise ValueError("CoinLore max_pages must be positive.")
    scan_target = min(page_size * max_pages, max(page_size, top_n * 3))
    page_count = min(max_pages, math.ceil(scan_target / page_size))
    records: list[CoinLoreMarketCapRecord] = []
    rejected: list[dict[str, Any]] = []
    for page in range(page_count):
        if page:
            sleeper(request_interval_seconds)
        url = f"{COINLORE_TICKERS_URL}?{urlencode({'start': page * page_size, 'limit': page_size})}"
        payload = fetch_json_with_retry(
            url,
            source_name="CoinLore tickers",
            max_retries=max_retries,
            retry_delay_seconds=request_interval_seconds,
            fetcher=fetcher,
            sleeper=sleeper,
        )
        raw_rows = payload.get("data")
        if not isinstance(raw_rows, list):
            raise ValueError("CoinLore tickers response must contain a data list.")
        for raw in raw_rows:
            if not isinstance(raw, dict):
                rejected.append({"provider_id": None, "reason": "record_not_an_object"})
                continue
            try:
                records.append(parse_coinlore_record(raw))
            except ValueError as exc:
                rejected.append(
                    {"provider_id": raw.get("id"), "symbol": raw.get("symbol"), "reason": str(exc)}
                )
        if len(raw_rows) < page_size:
            break
    records.sort(key=lambda item: (item.rank, item.provider_id))
    return records, rejected


__all__ = [
    "COINLORE_MAX_PAGES",
    "COINLORE_MAX_RETRIES",
    "COINLORE_PAGE_SIZE",
    "COINLORE_REQUEST_INTERVAL_SECONDS",
    "COINLORE_TICKERS_URL",
    "CoinLoreMarketCapRecord",
    "fetch_coinlore_market_caps",
    "parse_coinlore_record",
]
