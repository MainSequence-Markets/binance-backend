"""Pure order-execution logic: the batch contract, Binance order translation and ledger rows.

Nothing here reaches Binance, the markets runtime or the network; ``services.py`` does. The
vocabulary is the one the Hunch backend consumes: order statuses ``submitted``,
``partially_filled``, ``filled``, ``cancelled``, ``rejected``, ``expired`` and ``failed``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from typing import Any

from ms_markets_connectors.services import order_rows as _shared_order_rows
from ms_markets_connectors.services.execution import OrderBatchSubmission as OrderBatchSubmission
from ms_markets_connectors.services.execution import OrderLegSpec as OrderLegSpec
from ms_markets_connectors.services.execution import PreTradeCheck as PreTradeCheck
from ms_markets_connectors.services.execution import PreTradeCheckError as PreTradeCheckError
from ms_markets_connectors.services.execution import batch_status as batch_status
from ms_markets_connectors.services.execution import new_fills as new_fills
from ms_markets_connectors.services.execution import order_rows as order_rows
from ms_markets_connectors.services.order_rows import (
    ORDER_SIDE_SIGN,
    ORDER_STATUSES,
    QUANTITY_TOLERANCE,
    TERMINAL_ORDER_STATUSES,
    _enum_str,
    _float,
    _terminal_time,
    _utc,
    is_whole_quantity,
    rejected_record,
)

SUPPORTED_ORDER_TYPES: frozenset[str] = frozenset({"market"})
SUPPORTED_TIME_IN_FORCE: frozenset[str] = frozenset({"day"})


# Binance order statuses mapped to the contract vocabulary. ``done_for_day`` depends on the fill and
# is handled in :func:`map_binance_order_status`.
_BINANCE_STATUS_MAP: dict[str, str] = {
    "new": "submitted",
    "accepted": "submitted",
    "pending_new": "submitted",
    "accepted_for_bidding": "submitted",
    "pending_review": "submitted",
    "held": "submitted",
    "calculated": "submitted",
    "stopped": "submitted",
    "pending_cancel": "submitted",
    "pending_replace": "submitted",
    "partially_filled": "partially_filled",
    "filled": "filled",
    "canceled": "cancelled",
    "cancelled": "cancelled",
    "replaced": "cancelled",
    "expired": "expired",
    "expired_in_match": "expired",
    "rejected": "rejected",
    "suspended": "failed",
}


def map_binance_order_status(status: Any, *, filled_quantity: float, quantity: float) -> str:
    """Translate a Binance order status into the contract vocabulary."""
    normalized = (_enum_str(status) or "").strip().lower()
    if normalized == "done_for_day":
        return "filled" if filled_quantity + QUANTITY_TOLERANCE >= quantity else "expired"
    return _BINANCE_STATUS_MAP.get(normalized, "submitted")


@dataclass(slots=True)
class OrderRecord(_shared_order_rows.StoredOrder):
    binance_asset_id: str | None = None


def order_record_from_binance(record: OrderRecord, order: Any) -> OrderRecord:
    """Return ``record`` updated with the state of the Binance ``Order`` it was placed as."""
    quantity = _float(getattr(order, "qty", None), record.quantity) or record.quantity
    filled_quantity = _float(getattr(order, "filled_qty", None), 0.0) or 0.0
    status = map_binance_order_status(
        getattr(order, "status", None), filled_quantity=filled_quantity, quantity=quantity
    )
    average = _float(getattr(order, "filled_avg_price", None))
    return replace(
        record,
        status=status,
        broker_order_id=str(getattr(order, "id", "") or "") or record.broker_order_id,
        venue_status=_enum_str(getattr(order, "status", None)),
        filled_quantity=filled_quantity,
        average_fill_price=average if filled_quantity > 0 else None,
        submitted_at=_utc(getattr(order, "submitted_at", None)) or record.submitted_at,
        updated_at=_utc(getattr(order, "updated_at", None)) or record.updated_at,
        terminal_at=record.terminal_at or _terminal_time(order, status),
        venue_symbol=str(getattr(order, "symbol", "") or "") or record.venue_symbol,
        binance_asset_id=str(getattr(order, "asset_id", "") or "") or record.binance_asset_id,
    )


def parse_binance_asset_identifier(asset_identifier: str) -> uuid.UUID | None:
    """The Binance asset UUID behind a canonical ``BINANCE::<uuid>`` identifier, or ``None``."""
    from binance_connectors.assets.binance_asset_details import parse_binance_unique_identifier

    try:
        return parse_binance_unique_identifier(asset_identifier)
    except (TypeError, ValueError):
        return None


def _order_state(record: OrderRecord) -> dict[str, Any] | None:
    return _shared_order_rows._order_state(record, venue="binance")


def _order_fill(
    record: OrderRecord, *, batch_id: str, cash_asset_identifier: str
) -> dict[str, Any] | None:
    return _shared_order_rows._order_fill(
        record, batch_id=batch_id, cash_asset_identifier=cash_asset_identifier, venue="binance"
    )


def execution_rows(
    records: list[OrderRecord],
    *,
    account_identifier: str,
    batch_id: str,
    cash_asset_identifier: str,
) -> list[dict[str, Any]]:
    return _shared_order_rows.execution_rows(
        records,
        account_identifier=account_identifier,
        batch_id=batch_id,
        cash_asset_identifier=cash_asset_identifier,
        order_fill=_order_fill,
        order_state=_order_state,
    )


__all__ = [
    "ORDER_SIDE_SIGN",
    "ORDER_STATUSES",
    "SUPPORTED_ORDER_TYPES",
    "SUPPORTED_TIME_IN_FORCE",
    "TERMINAL_ORDER_STATUSES",
    "OrderBatchSubmission",
    "OrderLegSpec",
    "OrderRecord",
    "PreTradeCheck",
    "PreTradeCheckError",
    "batch_status",
    "execution_rows",
    "is_whole_quantity",
    "map_binance_order_status",
    "new_fills",
    "order_record_from_binance",
    "order_rows",
    "parse_binance_asset_identifier",
    "rejected_record",
]
