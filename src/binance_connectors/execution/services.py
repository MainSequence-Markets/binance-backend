"""Binance order execution for authorised applications (ADR 0016).

Submit, sync and cancel market-order batches on a registered account with that account's stored
credentials, exactly as the holdings capture does, and keep the ms-markets execution ledger
(ms-markets ADR 0064): one ``OrderManager`` row per batch, keyed by the caller's ``batch_id``, with
one Markets ``Order`` row per order, reserved before placement; and,
in this application's instances, one ``OrdersTS`` state row per order and one ``TradesTS`` row per
filled order, written by ``write_execution`` in one transaction. No order event is recorded: the
state row carries the order's status. After fills, a holdings snapshot is published through the
existing capture.

The preflight and submit do not repeat each other (ADR 0016, decision 3). The preflight runs every
pre-trade check and places nothing. Submit runs only the checks that protect what it places and
records, which Binance cannot enforce (``_check_batch`` without ``venue_rules``), and leaves the
account's status, the assets' tradability and fractions, the market hours and the buying power to
Binance.

Every provider and runtime collaborator is injectable through :class:`ExecutionDependencies`, so
the whole flow runs in tests against a fake Binance client and an in-memory ledger. The Binance
Agent has no tool over this module (ADR 0016): it is an HTTP capability for applications.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any

from ms_markets_connectors.services import order_batches as _shared_order_batches
from ms_markets_connectors.services.execution import (
    MarketsOrderReservations,
    reconcile,
    verify_intent,
    verify_reservation,
)
from ms_markets_connectors.services.order_batches import (
    ExecutionDependencies,
    ExecutionLedger,
    OrderBatchPreflight,
    OrderBatchResult,
    _answer,
    _enum_str,
    _float,
    _require_batch,
    _same_uid,
)

from binance_connectors.execution.orders import (
    SUPPORTED_ORDER_TYPES,
    SUPPORTED_TIME_IN_FORCE,
    OrderBatchSubmission,
    OrderRecord,
    PreTradeCheck,
    PreTradeCheckError,
    batch_status,
    execution_rows,
    is_whole_quantity,
    new_fills,
    order_record_from_binance,
    order_rows,
    parse_binance_asset_identifier,
    rejected_record,
)
from binance_connectors.holdings.account import DEFAULT_CASH_ASSET_IDENTIFIER
from binance_connectors.provider_identity import VENUE

logger = logging.getLogger(__name__)

LEDGER_SOURCE = "binance-connectors"

# Binance's own buying-power rule is the authority; this tolerance only absorbs rounding in the
# estimate built from the latest trade prices.
BUYING_POWER_TOLERANCE = 0.01
BINANCE_MESSAGE_LIMIT = 240


# --------------------------------------------------------------------------------------------------
# collaborators
# --------------------------------------------------------------------------------------------------


def _refused(label: str, failed: Sequence[Any]) -> None:
    """Fail when ms-markets lists rows it did not write (it writes the others, issue #128)."""
    if failed:
        for refusal in failed:
            logger.error("Execution %s row not written: %s", label, refusal)
        raise RuntimeError(f"Writing the execution {label} rows failed for {len(failed)} rows.")


class MarketsExecutionLedger(MarketsOrderReservations):
    """The real ledger: Markets ``OrderManager`` and ``Order`` rows, and this application's order
    states and trades.

    A batch and its orders are written through the Markets API in one call
    (``OrderManager.create_batch``); the orders' state rows and trades are written by
    ``write_execution`` into the ``binance_connectors.instances`` tables, in one MetaTables
    transaction with no update execution (ms-markets ADR 0064).
    """

    def get_batch(self, batch_id: str) -> Any | None:
        from msm.api.execution import OrderManager

        return OrderManager.get_by_unique_identifier(batch_id)

    def list_batches(self, account_uid: str, *, limit: int = 500) -> list[Any]:
        from msm.api.execution import OrderManager

        return OrderManager.filter(target_account_uid=uuid.UUID(str(account_uid)), limit=limit)

    def create_batch(
        self,
        *,
        batch_id: str,
        account_uid: str,
        target_time: dt.datetime,
        received_time: dt.datetime,
        status: str,
        metadata: dict[str, Any],
        orders: list[dict[str, Any]],
    ) -> Any:
        from msm.api.execution import OrderManager

        written = OrderManager.create_batch(
            unique_identifier=batch_id,
            target_account_uid=str(account_uid),
            target_time=target_time,
            order_received_time=received_time,
            status=status,
            metadata_json=metadata,
            orders=orders,
        )
        _refused("order", written.failed)
        return written.order_manager

    def update_batch(self, batch_uid: Any, **values: Any) -> None:
        from msm.api.execution import OrderManager

        OrderManager.update(batch_uid, **values)

    def registered_asset_identifiers(self, identifiers: Sequence[str]) -> set[str]:
        from binance_connectors.assets.resolution import assets_by_unique_identifiers

        return set(assets_by_unique_identifiers(list(identifiers)))

    def ensure_cash_asset(self) -> str:
        from binance_connectors.account.services import ensure_cash_currency_asset

        return ensure_cash_currency_asset(DEFAULT_CASH_ASSET_IDENTIFIER)

    def write_execution(self, entries: list[dict[str, Any]]) -> None:
        if not entries:
            return
        from msm.time_index.execution import write_execution

        from binance_connectors.instances import (
            BinanceOrderEventsStorage,
            BinanceOrdersStorage,
            BinanceTradesStorage,
        )

        written = write_execution(
            entries,
            orders_table=BinanceOrdersStorage,
            order_events_table=BinanceOrderEventsStorage,
            trades_table=BinanceTradesStorage,
        )
        _refused("state and trade", written.failed)


PriceReader = Callable[[Sequence[str]], Mapping[str, float]]


def binance_latest_trade_prices(credentials: Any) -> PriceReader:
    """Latest trade prices from Binance's data API, for the buying-power estimate."""

    def read(symbols: Sequence[str]) -> Mapping[str, float]:
        from binance_connectors.venue import MarketDataClient

        return MarketDataClient().prices(symbols)

    return read


def load_account_registration(account_uid: str) -> dict[str, Any]:
    """The registered account, or ``LookupError`` (404) when it is not a Binance registration."""
    from binance_connectors.account.services import get_account_registration
    from binance_connectors.runtime import account_runtime_models, start_markets_engine

    start_markets_engine(models=account_runtime_models())
    registration = get_account_registration(account_uid)
    if registration is None:
        raise LookupError(f"Binance account registration {account_uid!s} does not exist.")
    return registration


def build_dependencies(
    account_uid: str,
    registration: dict[str, Any],
    *,
    client: Any | None = None,
    ledger: ExecutionLedger | None = None,
) -> ExecutionDependencies:
    """Clients from the account's stored credentials, the markets ledger and the holdings capture.

    The capture uses ``registration`` rather than reading it again.
    """
    from binance_connectors.account.credentials import (
        build_binance_trading_client,
        resolve_registered_binance_credentials,
    )
    from binance_connectors.holdings.allocation import size_and_allocate
    from binance_connectors.holdings.services import capture_binance_account_holdings
    from binance_connectors.markets_api import account_target_positions

    credentials = resolve_registered_binance_credentials(registration)
    trading_client = client or build_binance_trading_client(
        credentials=credentials, paper=bool(registration["is_paper"])
    )
    price_reader = getattr(trading_client, "prices", None) or binance_latest_trade_prices(
        credentials
    )
    return ExecutionDependencies(
        client=trading_client,
        ledger=ledger or MarketsExecutionLedger(),
        price_reader=price_reader,
        capture_holdings=lambda: capture_binance_account_holdings(
            account_uid, client=trading_client, registration=registration
        ),
        allocate_holdings=lambda capture, target: size_and_allocate(
            account_uid,
            valuation_time=capture.time_index,
            equity=getattr(capture, "equity", None),
            price_reader=price_reader,
            target=target,
        ),
        read_target=lambda: account_target_positions(account_uid),
    )


def _markets_ledger() -> MarketsExecutionLedger:
    """The real ledger, once the Markets engine its reads need is started: the reads that go with
    the registration's must not race its start."""
    from binance_connectors.runtime import account_runtime_models, start_markets_engine

    start_markets_engine(models=account_runtime_models())
    return MarketsExecutionLedger()


def _start(
    account_uid: str,
    batch_id: str,
    deps: ExecutionDependencies | None,
    asset_identifiers: Sequence[str] | None = None,
) -> tuple[dict[str, Any], ExecutionDependencies, Any, Any]:
    return _shared_order_batches._start(
        account_uid,
        batch_id,
        deps,
        asset_identifiers,
        markets_ledger=_markets_ledger,
        provider_build_dependencies=build_dependencies,
        provider_load_account_registration=load_account_registration,
    )


# --------------------------------------------------------------------------------------------------
# results
# --------------------------------------------------------------------------------------------------


# --------------------------------------------------------------------------------------------------
# pre-trade checks
# --------------------------------------------------------------------------------------------------


def _binance_error_message(exc: Exception, default: str) -> str:
    try:
        message = str(exc.message)  # type: ignore[attr-defined]
    except Exception:
        return default
    message = " ".join(message.split())
    return message[:BINANCE_MESSAGE_LIMIT] or default


def _binance_status_code(exc: Exception) -> int | None:
    try:
        return exc.status_code  # type: ignore[attr-defined]
    except Exception:
        return None


def _reject_credentials_if_unauthorized(exc: Exception) -> None:
    from binance_connectors.account.credentials import BinanceCredentialsRejectedError

    if _binance_status_code(exc) == 401:
        raise BinanceCredentialsRejectedError() from None


def _validate_legs(submission: OrderBatchSubmission) -> list[PreTradeCheck]:
    return _shared_order_batches._validate_legs(
        submission,
        PreTradeCheck=PreTradeCheck,
        supported_order_types=SUPPORTED_ORDER_TYPES,
        supported_time_in_force=SUPPORTED_TIME_IN_FORCE,
    )


def _registration_checks(registration: dict[str, Any]) -> list[PreTradeCheck]:
    return _shared_order_batches._registration_checks(registration, PreTradeCheck=PreTradeCheck)


def _account_checks(account: Any) -> list[PreTradeCheck]:
    return _shared_order_batches._account_checks(account, PreTradeCheck=PreTradeCheck, venue=VENUE)


def _live_binance_asset(client: Any, asset_id: uuid.UUID) -> Any | None:
    """One Binance asset by immutable id, or ``None`` when Binance does not know it."""
    from binance_connectors.venue import APIError

    try:
        return client.get_asset(str(asset_id))
    except APIError as exc:
        _reject_credentials_if_unauthorized(exc)
        return None


def _readable_identifiers(submission: OrderBatchSubmission) -> dict[str, uuid.UUID]:
    return _shared_order_batches._readable_identifiers(
        submission, parse_asset_identifier=parse_binance_asset_identifier
    )


def _resolve_assets(
    deps: ExecutionDependencies,
    submission: OrderBatchSubmission,
    registered: Any = None,
    *,
    venue_rules: bool = True,
) -> tuple[list[OrderRecord], list[PreTradeCheck], list[str]]:
    """Resolve each leg's canonical identifier to the live Binance asset, which names the symbol
    the order is placed under, and check the asset is registered here; with ``venue_rules``,
    also that Binance would trade it (tradable, fractionable for a fraction).

    The registered set is one markets query, ``registered`` when the caller read it already (as a
    ``_settled`` answer). Binance offers no batched asset lookup by id, so the live state is one
    request per distinct asset of the batch, all together (issue #46); the stored
    ``BinanceAssetDetails`` are registration-time facts and not a pre-trade gate.
    """
    from binance_connectors.markets_api import each_together

    readable = _readable_identifiers(submission)
    if registered is None:
        registered = deps.ledger.registered_asset_identifiers(list(readable))
    registered = _answer(registered)
    from binance_connectors.venue import TradingClient, validate_quantity

    if isinstance(deps.client, TradingClient):
        order_prices = deps.client.prepare_orders([leg.symbol.upper() for leg in submission.legs])
    live_assets: dict[str, Any] = dict(
        zip(
            readable,
            each_together(partial(_live_binance_asset, deps.client), readable.values()),
            strict=True,
        )
    )

    def validate(leg, asset, venue_symbol):
        import re

        if not re.fullmatch(r"[a-zA-Z0-9._:/-]{1,36}", leg.client_order_id):
            raise ValueError("Invalid Binance client order ID.")
        if venue_symbol != leg.symbol.upper():
            raise ValueError("Registered symbol does not match order.")
        if venue_symbol not in order_prices or order_prices[venue_symbol] <= 0:
            raise ValueError("Binance order price unavailable.")
        validate_quantity(asset.filters, leg.quantity, order_prices[venue_symbol])

    return _shared_order_batches.resolve_order_assets(
        submission,
        venue=VENUE,
        readable=readable,
        registered=registered,
        live_assets=live_assets,
        record_type=OrderRecord,
        venue_rules=venue_rules,
        invalid_identifier_message="The asset identifier is not a Binance asset (BINANCE::<uuid>).",
        validate=validate if isinstance(deps.client, TradingClient) else None,
    )


def _market_hours_check(
    deps: ExecutionDependencies, submission: OrderBatchSubmission
) -> list[PreTradeCheck]:
    return _shared_order_batches._market_hours_check(deps, submission, PreTradeCheck=PreTradeCheck)


def _buying_power_check(
    deps: ExecutionDependencies, account: Any, records: list[OrderRecord]
) -> tuple[list[PreTradeCheck], list[str]]:
    """Estimate the net cash the buys need against Binance's buying power."""
    from binance_connectors.settings import FAMILY

    if FAMILY == "usdm":
        return [], ["Binance checks available margin at submission."]
    return _shared_order_batches.cash_buying_power_check(
        deps, account, records, venue=VENUE, tolerance=BUYING_POWER_TOLERANCE
    )


def _read_account(deps: ExecutionDependencies, registration: dict[str, Any]) -> Any:
    from binance_connectors.account.credentials import read_binance_account_or_reject

    account = read_binance_account_or_reject(deps.client)
    if str(getattr(account, "id", "")) != str(registration["binance_account_id"]):
        raise ValueError(
            "The supplied keys resolve to a different Binance account than the registered row."
        )
    return account


def _check_batch(
    deps: ExecutionDependencies,
    registration: dict[str, Any],
    submission: OrderBatchSubmission,
    registered: Any = None,
    *,
    venue_rules: bool = True,
) -> tuple[list[OrderRecord], list[PreTradeCheck], list[str]]:
    """The checks of a batch.

    Without ``venue_rules`` they are submit's: the request, the Binance account the keys open, the
    registration's own state, and each asset's identity at Binance and registration here. They
    protect what submit places and records, and Binance cannot enforce them. ``venue_rules`` adds
    what Binance refuses an order for on its own, for the preflight to report before anything is
    placed: the account's status, each asset's tradability and fractions, the market hours and
    the buying power. Submit leaves those to Binance, which answers each order it refuses.

    The Binance account, the assets and the clock are read together (issue #46); a failed read
    raises in that order. The buying power waits for the account and the assets' venue symbols.
    """
    from binance_connectors.venue import TradingClient

    return _shared_order_batches.check_batch(
        validate_legs=lambda: _validate_legs(submission),
        read_account=lambda: _read_account(deps, registration),
        resolve_assets=lambda: _resolve_assets(
            deps, submission, registered, venue_rules=venue_rules
        ),
        registration_checks=lambda: _registration_checks(registration),
        account_checks=_account_checks
        if venue_rules or isinstance(deps.client, TradingClient)
        else None,
        market_hours=partial(_market_hours_check, deps, submission) if venue_rules else None,
        buying_power=partial(_buying_power_check, deps) if venue_rules else None,
    )


# --------------------------------------------------------------------------------------------------
# Binance orders
# --------------------------------------------------------------------------------------------------


def _find_binance_order(client: Any, client_order_id: str, symbol: str) -> Any | None:
    from binance_connectors.venue import APIError

    try:
        return client.get_order_by_client_id(client_order_id, symbol=symbol)
    except APIError as exc:
        _reject_credentials_if_unauthorized(exc)
        if _binance_status_code(exc) in (404, 422):
            return None
        raise


def _place_order(deps: ExecutionDependencies, record: OrderRecord, now: dt.datetime) -> OrderRecord:
    from binance_connectors.venue import APIError, MarketOrderRequest

    request = MarketOrderRequest(
        symbol=record.venue_symbol or record.symbol,
        qty=float(record.quantity),
        side=record.side,
        client_order_id=record.client_order_id,
    )
    try:
        order = deps.client.submit_order(request)
    except APIError as exc:
        _reject_credentials_if_unauthorized(exc)
        if _binance_status_code(exc) in (400, 422):
            existing = _find_binance_order(
                deps.client, record.client_order_id, record.venue_symbol or record.symbol
            )
            if existing is not None:
                verify_intent(record, None, existing)
                return order_record_from_binance(record, existing)
        if _binance_status_code(exc) >= 500:
            raise
        return rejected_record(
            record, message=_binance_error_message(exc, "Binance refused the order."), when=now
        )
    return order_record_from_binance(record, order)


def _refresh(deps: ExecutionDependencies, records: list[OrderRecord]) -> list[OrderRecord]:
    """Re-read every order Binance holds, together (issue #46); orders refused at submission keep
    their state."""
    from binance_connectors.markets_api import each_together

    def refreshed(record: OrderRecord) -> OrderRecord:
        if record.terminal and not record.broker_order_id:
            return record
        order = _find_binance_order(
            deps.client, record.client_order_id, record.venue_symbol or record.symbol
        )
        return reconcile(record, record, order, translate=order_record_from_binance) or record

    return each_together(refreshed, records)


def _wait_for_terminal(
    deps: ExecutionDependencies, records: list[OrderRecord]
) -> list[OrderRecord]:
    return _shared_order_batches._wait_for_terminal(deps, records, refresh=_refresh)


# --------------------------------------------------------------------------------------------------
# ledger
# --------------------------------------------------------------------------------------------------


def _records_from_batch(batch: Any) -> list[OrderRecord]:
    return _shared_order_batches._records_from_batch(batch, OrderRecord=OrderRecord)


def _batch_metadata(
    registration: dict[str, Any],
    records: list[OrderRecord],
    *,
    warnings: list[str],
    now: dt.datetime,
    holdings_set_uid: str | None,
    previous: dict[str, Any] | None,
    holdings_time: dt.datetime | None = None,
) -> dict[str, Any]:
    return _shared_order_batches._batch_metadata(
        registration,
        records,
        warnings=warnings,
        now=now,
        holdings_set_uid=holdings_set_uid,
        previous=previous,
        holdings_time=holdings_time,
        ledger_source=LEDGER_SOURCE,
        venue=VENUE,
    )


def _publish_after_fills(
    deps: ExecutionDependencies, account_uid: str
) -> tuple[Any | None, list[str]]:
    from binance_connectors.holdings.allocation import UNREAD

    return _shared_order_batches._publish_after_fills(deps, account_uid, unread_target=UNREAD)


def _write_entries(deps: ExecutionDependencies, entries: list[dict[str, Any]]) -> None:
    if any(entry["trades"] for entry in entries):
        deps.ledger.ensure_cash_asset()
    deps.ledger.write_execution(entries)


def _persist(
    deps: ExecutionDependencies,
    registration: dict[str, Any],
    *,
    batch_id: str,
    batch: Any | None,
    previous: list[OrderRecord],
    records: list[OrderRecord],
    now: dt.datetime,
    warnings: list[str],
    message: str | None = None,
) -> OrderBatchResult:
    return _shared_order_batches._persist(
        deps,
        registration,
        batch_id=batch_id,
        batch=batch,
        previous=previous,
        records=records,
        now=now,
        warnings=warnings,
        message=message,
        ports=_shared_order_batches.PersistPorts(
            write_entries=_write_entries,
            update_batch=deps.ledger.update_batch,
            cash_identifier=DEFAULT_CASH_ASSET_IDENTIFIER,
            batch_status=batch_status,
            execution_rows=execution_rows,
            new_fills=new_fills,
            batch_metadata=_batch_metadata,
            publish_after_fills=_publish_after_fills,
        ),
    )


# --------------------------------------------------------------------------------------------------
# public services
# --------------------------------------------------------------------------------------------------


def preflight_order_batch(
    account_uid: str,
    submission: OrderBatchSubmission,
    *,
    deps: ExecutionDependencies | None = None,
) -> OrderBatchPreflight:
    return _shared_order_batches.preflight_order_batch(
        account_uid,
        submission,
        deps=deps,
        PreTradeCheck=PreTradeCheck,
        check_batch=_check_batch,
        readable_identifiers=_readable_identifiers,
        start=_start,
    )


def submit_order_batch(
    account_uid: str,
    submission: OrderBatchSubmission,
    *,
    deps: ExecutionDependencies | None = None,
) -> OrderBatchResult:
    """Place a batch of market orders on the account.

    Submit runs only the checks that protect what it places and records (``_check_batch`` without
    ``venue_rules``); what Binance refuses on its own is the preflight's to report, and an order
    Binance refuses at submission comes back ``rejected`` with Binance's reason. Binance decides the
    market hours: a day order placed while the market is closed is queued for the next session.

    Idempotent on ``client_order_id``: an order Binance already holds under that identifier is
    read back instead of placed again, so a retried submission never doubles a trade. Sells are
    placed before buys. An order Binance refuses is returned as ``rejected`` with Binance's reason;
    the rest of the batch proceeds. Binance takes one order per request, so the orders of one
    step (the lookups, the sells, the buys) go together (issue #46).
    """
    from binance_connectors.markets_api import each_together

    registration, deps, batch, registered = _start(
        account_uid, submission.batch_id, deps, list(_readable_identifiers(submission))
    )
    plan = _shared_order_batches.plan_submission(
        account_uid=account_uid,
        batch=batch,
        check=lambda: _check_batch(deps, registration, submission, registered, venue_rules=False),
        records_from_batch=_records_from_batch,
        now=deps.now,
        translate=order_record_from_binance,
        lookup=lambda record: _find_binance_order(
            deps.client, record.client_order_id, record.venue_symbol or record.symbol
        ),
    )
    records, warnings, now = plan.records, plan.warnings, plan.now
    # Reserve both a unique batch and immutable account-scoped rows before placement.
    identifier = str(registration["unique_identifier"])
    if batch is None:
        metadata = _batch_metadata(
            registration, records, warnings=warnings, now=now, holdings_set_uid=None, previous=None
        )
        batch = deps.ledger.claim_batch(
            batch_id=submission.batch_id, account_uid=account_uid, when=now, metadata=metadata
        )
        batch = deps.ledger.create_batch(
            batch_id=submission.batch_id,
            account_uid=account_uid,
            target_time=now,
            received_time=now,
            status="submitting",
            metadata=metadata,
            orders=order_rows(records, account_identifier=identifier),
        )
    placed = plan.ordered_results(
        batch_id=submission.batch_id,
        submitting=getattr(batch, "status", None) == "submitting",
        reservations=partial(deps.ledger.reserved_orders, identifier),
        place_group=lambda group: each_together(
            lambda record: _place_order(deps, record, now), group
        ),
        wait_for_sells=partial(_wait_for_terminal, deps),
    )
    final = _refresh(deps, placed)
    message = _shared_order_batches.submission_message(final, VENUE)
    return _persist(
        deps,
        registration,
        batch_id=submission.batch_id,
        batch=batch,
        previous=plan.previous,
        records=final,
        now=now,
        warnings=warnings,
        message=message,
    )


def sync_order_batch(
    account_uid: str,
    batch_id: str,
    *,
    deps: ExecutionDependencies | None = None,
) -> OrderBatchResult:
    return _shared_order_batches.sync_order_batch(
        account_uid,
        batch_id,
        deps=deps,
        refresh=_refresh,
        persist=_persist,
        records_from_batch=_records_from_batch,
        start=_start,
    )


def cancel_order_batch(
    account_uid: str,
    batch_id: str,
    *,
    deps: ExecutionDependencies | None = None,
) -> OrderBatchResult:
    """Ask Binance to cancel every open order of the batch, then record the resulting states.

    Binance cancels asynchronously: an order can still read ``submitted`` (``pending_cancel`` at
    Binance) right after this call; the next sync settles it. Binance cancels one order per
    request, so the batch's cancellations go together (issue #46).
    """
    from binance_connectors.markets_api import each_together
    from binance_connectors.venue import APIError

    registration, deps, batch, _ = _start(account_uid, batch_id, deps)
    batch = _require_batch(batch, account_uid, batch_id)
    previous = _records_from_batch(batch)
    current = _refresh(deps, previous)

    def cancel(record: OrderRecord) -> str | None:
        """None once Binance took the cancellation, else the warning saying why not."""
        try:
            deps.client.cancel_order_by_id(
                record.broker_order_id, symbol=record.venue_symbol or record.symbol
            )
        except APIError as exc:
            _reject_credentials_if_unauthorized(exc)
            return f"{record.client_order_id}: " + _binance_error_message(
                exc, "Binance did not accept the cancellation."
            )
        return None

    records, warnings, message = _shared_order_batches.cancellation_outcome(
        current, cancel_group=partial(each_together, cancel), refresh=partial(_refresh, deps)
    )
    return _persist(
        deps,
        registration,
        batch_id=batch_id,
        batch=batch,
        previous=previous,
        records=records,
        now=deps.now(),
        warnings=warnings,
        message=message,
    )


def list_account_orders(
    account_uid: str,
    *,
    batch_id: str | None = None,
    limit: int = 25,
    offset: int = 0,
    ledger: ExecutionLedger | None = None,
) -> tuple[list[dict[str, Any]], int]:
    return _shared_order_batches.list_account_orders(
        account_uid,
        batch_id=batch_id,
        limit=limit,
        offset=offset,
        ledger=ledger,
        markets_ledger=_markets_ledger,
        provider_load_account_registration=load_account_registration,
        records_from_batch=_records_from_batch,
    )


__all__ = [
    "ExecutionDependencies",
    "ExecutionLedger",
    "MarketsExecutionLedger",
    "OrderBatchPreflight",
    "OrderBatchResult",
    "binance_latest_trade_prices",
    "build_dependencies",
    "cancel_order_batch",
    "list_account_orders",
    "load_account_registration",
    "preflight_order_batch",
    "submit_order_batch",
    "sync_order_batch",
]
