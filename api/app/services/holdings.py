from __future__ import annotations

import datetime as dt
from typing import Any

from msm.api.base import operation_result_rows
from msm.data_nodes.accounts.storage import AccountHoldingsStorage
from msm.repositories.crud import search_model

from .accounts import capture_holdings, preflight_holdings
from .common import collection_response, json_safe


def _context():
    from msm.bootstrap import get_runtime

    return get_runtime().context


def _utc(value: Any) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return (
        parsed.replace(tzinfo=dt.timezone.utc)
        if parsed.tzinfo is None
        else parsed.astimezone(dt.timezone.utc)
    )


def _account_rows(account_uid: str) -> list[dict[str, Any]]:
    result = search_model(
        _context(),
        model=AccountHoldingsStorage,
        filters={"account_uid": account_uid},
        limit=500,
    )
    return [json_safe(row) for row in operation_result_rows(result)]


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
    rows = _account_rows(account_uid)
    if as_of is not None:
        normalized_as_of = _utc(as_of)
        rows = [row for row in rows if _utc(row["time_index"]) <= normalized_as_of]
    if asset_identifiers:
        allowed = set(asset_identifiers)
        rows = [row for row in rows if row.get("asset_identifier") in allowed]
    if latest_only and rows:
        latest = max(_utc(row["time_index"]) for row in rows)
        rows = [row for row in rows if _utc(row["time_index"]) == latest]
    key = ordering.removeprefix("-")
    rows.sort(key=lambda row: str(row.get(key) or ""), reverse=ordering.startswith("-"))
    return collection_response(
        items=rows[offset : offset + limit],
        total=len(rows),
        limit=limit,
        offset=offset,
    )


def get_holdings_snapshot(account_uid: str, holdings_set_uid: str) -> dict[str, Any] | None:
    rows = [
        row
        for row in _account_rows(account_uid)
        if str(row.get("holdings_set_uid")) == holdings_set_uid
    ]
    if not rows:
        return None
    return {
        "account_uid": account_uid,
        "holdings_set_uid": holdings_set_uid,
        "time_index": rows[0]["time_index"],
        "positions": rows,
    }
