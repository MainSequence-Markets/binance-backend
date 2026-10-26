"""Account holdings, read through the Markets API (ms-markets ADR 0047).

Holdings live in Markets' ``AccountHoldingsStorage`` table, which this connector publishes into
and never reads directly. The holdings sets of an account are paged with
``AccountHoldingsSet.filter``; the rows of one set come from ``AccountHoldingsSnapshots.get``, one
Markets call per set. A listing reads at most ``MAX_HOLDINGS_ROWS`` rows, newest sets first, the
bound the previous direct read had.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from .accounts import capture_holdings, preflight_holdings
from .common import collection_response, json_safe

MAX_HOLDINGS_ROWS = 500
MAX_HOLDINGS_SETS = 500


def _utc(value: Any) -> dt.datetime:
    if isinstance(value, dt.datetime):
        parsed = value
    else:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return (
        parsed.replace(tzinfo=dt.timezone.utc)
        if parsed.tzinfo is None
        else parsed.astimezone(dt.timezone.utc)
    )


def _holdings_sets(account_uid: str, **filters: Any) -> list[Any]:
    """The account's holdings sets, newest first (one Markets row call)."""

    from msm.api.accounts import AccountHoldingsSet

    return AccountHoldingsSet.filter(
        account_uid=account_uid,
        order_by="-time_index",
        limit=MAX_HOLDINGS_SETS,
        **filters,
    )


def _holdings_row(
    row: dict[str, Any], *, account_uid: str, holdings_set_uid: str
) -> dict[str, Any]:
    """An ``AccountHoldingsStorage``-shaped row from a Markets holdings snapshot row."""

    quantity = row.get("quantity")
    return {
        "time_index": row.get("time_index"),
        "account_uid": account_uid,
        "asset_identifier": str(row.get("asset_identifier") or ""),
        "holdings_set_uid": holdings_set_uid,
        "quantity": None if quantity in (None, "") else float(quantity),
        "direction": int(row.get("direction") or 1),
        "target_trade_time": row.get("target_trade_time"),
        "extra_details": dict(row.get("extra_details") or {}),
    }


def _set_rows(account_uid: str, holdings_set: Any) -> list[dict[str, Any]]:
    """The rows of one holdings set (one Markets call)."""

    from msm.api.accounts import AccountHoldingsSnapshots

    snapshot = AccountHoldingsSnapshots.get(
        account_uid=account_uid, holdings_date=holdings_set.time_index
    )
    if not snapshot or str(snapshot.get("holdings_set_uid")) != str(holdings_set.uid):
        return []
    return [
        json_safe(
            _holdings_row(row, account_uid=account_uid, holdings_set_uid=str(holdings_set.uid))
        )
        for row in snapshot.get("holdings") or []
    ]


def _account_rows(
    account_uid: str, *, as_of: dt.datetime | None = None, latest_only: bool = False
) -> list[dict[str, Any]]:
    sets = _holdings_sets(account_uid)
    if as_of is not None:
        sets = [item for item in sets if _utc(item.time_index) <= as_of]
    if latest_only:
        sets = sets[:1]
    rows: list[dict[str, Any]] = []
    for holdings_set in sets:
        if len(rows) >= MAX_HOLDINGS_ROWS:
            break
        rows.extend(_set_rows(account_uid, holdings_set))
    return rows[:MAX_HOLDINGS_ROWS]


def list_holdings(
    account_uid: str,
    *,
    limit: int,
    offset: int,
    as_of: dt.datetime | None = None,
    latest_only: bool = False,
    asset_identifiers: list[str] | None = None,
    ordering: str = "-time_index",
):
    rows = _account_rows(
        account_uid,
        as_of=_utc(as_of) if as_of is not None else None,
        latest_only=latest_only,
    )
    if asset_identifiers:
        allowed = set(asset_identifiers)
        rows = [row for row in rows if row.get("asset_identifier") in allowed]
    key = ordering.removeprefix("-")
    rows.sort(key=lambda row: str(row.get(key) or ""), reverse=ordering.startswith("-"))
    return collection_response(
        items=rows[offset : offset + limit],
        total=len(rows),
        limit=limit,
        offset=offset,
    )


def get_holdings_snapshot(account_uid: str, holdings_set_uid: str) -> dict[str, Any] | None:
    sets = _holdings_sets(account_uid, uid=holdings_set_uid)
    if not sets:
        return None
    rows = _set_rows(account_uid, sets[0])
    if not rows:
        return None
    return {
        "account_uid": account_uid,
        "holdings_set_uid": holdings_set_uid,
        "time_index": rows[0]["time_index"],
        "positions": rows,
    }


__all__ = [
    "MAX_HOLDINGS_ROWS",
    "capture_holdings",
    "get_holdings_snapshot",
    "list_holdings",
    "preflight_holdings",
]
