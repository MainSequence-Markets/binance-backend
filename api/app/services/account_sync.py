"""Account sync: the venue-neutral holdings capture, answered as an ms-markets observable operation.

``POST /v1/accounts/{account_uid}/actions/sync`` runs the same capture as
``.../holdings/actions/capture`` inside the request: it reads the registration once, reads the
Binance account with its stored keys and publishes one ``AccountHoldingsSet`` into ms-markets in one
Markets call (``registerAccount``, ms-markets ADR 0051). It answers 200 with a terminal
``ObservableOperation[AccountSyncRequest, AccountSyncResult]`` (``action: "account_sync"``), which
``GET /v1/operations/{operation_uid}`` returns to the acting owner that started it (ADR 0022).

A refused request is an HTTP error and starts no operation: an unknown account (404) or an account
with no stored keys (409 ``account_credentials_missing``). A capture that ran and failed is a
``failed`` operation whose ``error`` is the sanitized one ``api_http_error`` gives. Nothing here
logs, stores or returns a key value; the operation carries only the account uid.
"""

from __future__ import annotations

from typing import Any

from msm.api.http import (
    InMemoryOperationStore,
    ObservableOperation,
    OperationError,
    OperationNotFoundError,
    api_error,
)

from src.account.ownership import AccountOwner
from src.account.services import detail_row_has_credentials

from ..errors import api_http_error
from ..schemas import AccountSyncOperationResponse, AccountSyncRequest, AccountSyncResult
from . import accounts

ACCOUNT_SYNC_ACTION = "account_sync"
_CAPTURE_STEP = ("capture", "Read the Binance account and publish its holdings")

_OPERATIONS = InMemoryOperationStore[AccountSyncRequest, AccountSyncResult]()


def operation_owner_key(owner: AccountOwner) -> str:
    """Who an operation belongs to: a Main Sequence user's UID, or an external person's pair.

    A vouched call's operation belongs to the person, not to the vouching caller, so the same
    caller acting for another person never reads it (ADR 0022).
    """

    if not owner.is_external:
        return owner.user_uid
    return f"{owner.gateway_uid}/{owner.user_uid}"


def _operation_model(
    operation: ObservableOperation[AccountSyncRequest, AccountSyncResult],
) -> AccountSyncOperationResponse:
    return AccountSyncOperationResponse.model_validate(operation.model_dump(mode="python"))


def _require_syncable(
    account_uid: str, registration: accounts.AccountRegistration | None
) -> accounts.AccountRegistration:
    """The account's registration, read now unless the caller has; refused when it cannot sync."""

    if registration is None:
        registration = accounts.read_registration(account_uid)
    if registration is None:
        raise LookupError(f"Binance account registration {account_uid} does not exist.")
    if not detail_row_has_credentials(registration.detail):
        raise api_error(
            status_code=409,
            code="account_credentials_missing",
            message=(
                f"Binance account {account_uid} has no stored API keys. Store them with "
                "PATCH /v1/accounts/{account_uid} (api_key and api_secret) or register the "
                "account again."
            ),
        )
    return registration


def _failure(exc: Exception) -> OperationError:
    http_error = api_http_error(exc)
    detail = http_error.detail if isinstance(http_error.detail, dict) else {}
    return OperationError(
        code=str(detail.get("code") or "dependency_unavailable"),
        message=str(
            detail.get("message") or "The operation could not be completed by a required service."
        ),
        retryable=bool(detail.get("retryable", http_error.status_code >= 500)),
    )


def _result(capture: dict[str, Any]) -> AccountSyncResult:
    return AccountSyncResult(
        account_uid=str(capture["account_uid"]),
        holdings_set_uid=(
            str(capture["holdings_set_uid"]) if capture.get("holdings_set_uid") else None
        ),
        time_index=capture["time_index"],
        holdings_rows=int(capture["holdings_rows"]),
        extra={"unresolved_symbols": list(capture.get("unresolved_symbols") or [])},
    )


def sync_account(
    account_uid: str,
    *,
    owner_uid: str,
    registration: accounts.AccountRegistration | None = None,
) -> AccountSyncOperationResponse:
    """Capture the account's holdings now and return the terminal operation.

    ``registration`` is the one the route's access check read; without it the account is read
    here, once, and the capture reuses that read.
    """

    registration = _require_syncable(account_uid, registration)
    operation = _OPERATIONS.create(
        action=ACCOUNT_SYNC_ACTION,
        request=AccountSyncRequest(account_uid=account_uid),
        owner_uid=owner_uid,
        steps=[_CAPTURE_STEP],
    )
    operation_uid = operation.operation_uid
    _OPERATIONS.start(operation_uid, step_key=_CAPTURE_STEP[0])
    try:
        result = _result(accounts.capture_holdings(account_uid, registration=registration))
    except Exception as exc:
        return _operation_model(_OPERATIONS.fail(operation_uid, error=_failure(exc)))
    return _operation_model(_OPERATIONS.succeed(operation_uid, result=result))


def get_sync_operation(operation_uid: str, *, owner_uid: str) -> AccountSyncOperationResponse:
    """The operation, only to the caller that started it; anyone else gets ``LookupError``."""

    try:
        operation = _OPERATIONS.get(operation_uid, owner_uid=owner_uid)
    except OperationNotFoundError as exc:
        raise LookupError(f"Operation {operation_uid} does not exist.") from exc
    return _operation_model(operation)


__all__ = ["ACCOUNT_SYNC_ACTION", "get_sync_operation", "operation_owner_key", "sync_account"]
