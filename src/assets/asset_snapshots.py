from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping
from typing import Any

from ..settings import (
    BINANCE_COINM_FUTURES_UID_SUFFIX,
    BINANCE_COINM_FUTURES_VENUE,
    BINANCE_EXCHANGE_CODE,
    BINANCE_FUTURES_UID_SUFFIX,
    BINANCE_FUTURES_VENUE,
    BINANCE_OPTIONS_UID_SUFFIX,
    BINANCE_OPTIONS_VENUE,
    BINANCE_UID_SUFFIX,
)


SnapshotInput = Mapping[str, Any] | Any


def normalize_asset_snapshot_time(value: dt.datetime | None = None) -> dt.datetime:
    resolved = value or dt.datetime.now(dt.timezone.utc)
    if resolved.tzinfo is None:
        return resolved.replace(tzinfo=dt.timezone.utc)
    return resolved.astimezone(dt.timezone.utc)


def binance_symbol_from_unique_identifier(unique_identifier: str) -> str:
    identifier = str(unique_identifier).strip()
    for suffix in (
        BINANCE_COINM_FUTURES_UID_SUFFIX,
        BINANCE_OPTIONS_UID_SUFFIX,
        BINANCE_FUTURES_UID_SUFFIX,
        BINANCE_UID_SUFFIX,
    ):
        if identifier.endswith(suffix):
            return identifier[: -len(suffix)].split("/", maxsplit=1)[0].upper()
    return identifier.split("__", maxsplit=1)[0].split("/", maxsplit=1)[0].upper()


def binance_exchange_code_from_unique_identifier(unique_identifier: str) -> str:
    identifier = str(unique_identifier).strip()
    if identifier.endswith(BINANCE_COINM_FUTURES_UID_SUFFIX):
        return BINANCE_COINM_FUTURES_VENUE
    if identifier.endswith(BINANCE_OPTIONS_UID_SUFFIX):
        return BINANCE_OPTIONS_VENUE
    if identifier.endswith(BINANCE_FUTURES_UID_SUFFIX):
        return BINANCE_FUTURES_VENUE
    return BINANCE_EXCHANGE_CODE


def build_asset_snapshot_row(
    *,
    asset_identifier: str,
    symbol: str | None = None,
    time_index: dt.datetime | None = None,
    exchange_code: str | None = None,
    asset_ticker_group_id: str | None = None,
) -> dict[str, Any]:
    resolved_symbol = (
        symbol or binance_symbol_from_unique_identifier(asset_identifier)
    ).strip()
    if not resolved_symbol:
        raise ValueError(
            f"Cannot build AssetSnapshot row for {asset_identifier!r}: empty symbol."
        )
    return {
        "time_index": normalize_asset_snapshot_time(time_index),
        "asset_identifier": asset_identifier,
        "name": resolved_symbol,
        "ticker": resolved_symbol,
        "exchange_code": exchange_code or binance_exchange_code_from_unique_identifier(
            asset_identifier
        ),
        "asset_ticker_group_id": asset_ticker_group_id or resolved_symbol[:12],
    }


def build_asset_snapshot_rows(
    snapshots: Iterable[SnapshotInput],
    *,
    time_index: dt.datetime | None = None,
) -> list[dict[str, Any]]:
    resolved_time = normalize_asset_snapshot_time(time_index)
    rows: list[dict[str, Any]] = []
    for snapshot in snapshots:
        payload = (
            dict(snapshot)
            if isinstance(snapshot, Mapping)
            else {
                field: getattr(snapshot, field)
                for field in (
                    "asset_identifier",
                    "unique_identifier",
                    "symbol",
                    "name",
                    "ticker",
                    "exchange_code",
                    "asset_ticker_group_id",
                )
                if hasattr(snapshot, field)
            }
        )
        asset_identifier = payload.get("asset_identifier") or payload.get("unique_identifier")
        if not isinstance(asset_identifier, str) or not asset_identifier.strip():
            raise ValueError("AssetSnapshot rows require a non-empty asset_identifier.")
        symbol = payload.get("symbol") or payload.get("ticker") or payload.get("name")
        rows.append(
            build_asset_snapshot_row(
                asset_identifier=asset_identifier.strip(),
                symbol=str(symbol).strip() if symbol else None,
                time_index=payload.get("time_index") or resolved_time,
                exchange_code=payload.get("exchange_code"),
                asset_ticker_group_id=payload.get("asset_ticker_group_id"),
            )
        )
    return rows


def publish_asset_current_snapshots(
    snapshots: Iterable[SnapshotInput],
    *,
    time_index: dt.datetime | None = None,
) -> Any:
    rows = build_asset_snapshot_rows(snapshots, time_index=time_index)
    if not rows:
        return None

    from msm.data_nodes.assets import AssetSnapshot

    node = AssetSnapshot().set_snapshots(rows)
    error_on_last_update, frame = node.run(debug_mode=True, force_update=True)
    if error_on_last_update:
        raise RuntimeError(
            "AssetSnapshot update failed for asset identifiers: "
            f"{[row['asset_identifier'] for row in rows]!r}."
        )
    return frame


__all__ = [
    "binance_exchange_code_from_unique_identifier",
    "binance_symbol_from_unique_identifier",
    "build_asset_snapshot_row",
    "build_asset_snapshot_rows",
    "normalize_asset_snapshot_time",
    "publish_asset_current_snapshots",
]
