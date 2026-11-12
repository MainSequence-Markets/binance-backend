"""Account registrations: this connector's detail rows plus Markets ``Account`` rows.

The detail rows (``binance_connectors__acct_spot`` and ``__acct_usdm``) are this connector's own
tables, read on its runtime; the credential envelopes never leave this module except to
``src.account.services``, which decrypts them. The ``Account`` rows are a Markets registry, read and
updated through the Markets API (ms-markets ADR 0047): a listing pages on the detail tables and
hydrates their accounts with one batch row call.

A holdings capture (the sync, capture and refresh routes) reads the registration once, the
``Account`` and its detail row, and hands it to ``sync_binance_account``, which makes one Markets
call. A route that has already read it for the access check (ADR 0022) passes it on.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from msm.api.base import operation_result_rows
from msm.api.http import not_found
from msm.repositories.crud import get_model_by_uid

from src.account.binance_account_details import CREDENTIAL_COLUMNS
from src.account.ownership import (
    OWNER_GATEWAY_COLUMN,
    OWNER_USER_COLUMN,
    AccountOwnedByAnotherError,
    AccountOwner,
    registered_owner,
    require_owner_may_register,
)
from src.account.services import (
    AccountRegistrationResult,
    BinanceCredentials,
    account_family_from_row,
    delete_account_credentials,
    detail_model_for_family,
    detail_row_has_credentials,
    is_binance_account_row,
    plan_binance_account,
    register_binance_account,
    store_account_credentials,
    sync_binance_account,
)

from ..identity import acting_owner, acting_user_uid
from ..schemas import AccountRegistrationRequest, AccountResponse, AccountUpdateRequest
from .common import collection_response

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AccountRegistration:
    """A registered account as read once: its Markets ``Account`` row and its detail row.

    ``stored_detail`` is the detail row as stored, credential envelopes included, for
    ``sync_binance_account``; no response carries it. ``detail`` is the same row with each
    credential column replaced by whether it is set.
    """

    account: dict[str, Any]
    stored_detail: dict[str, Any] | None = field(repr=False)

    @property
    def uid(self) -> str:
        return str(self.account["uid"])

    @property
    def family(self) -> str:
        return account_family_from_row(self.account)

    @property
    def detail(self) -> dict[str, Any]:
        return _public_detail(self.stored_detail)


def _context():
    from msm.bootstrap import get_runtime

    return get_runtime().context


def _first_row(result: Any) -> dict[str, Any] | None:
    rows = operation_result_rows(result)
    return rows[0] if rows else None


def _public_detail(row: Mapping[str, Any] | None) -> dict[str, Any]:
    """A detail row with each credential column replaced by whether it is set."""

    if not row:
        return {}
    return {
        key: (bool(value) if key in CREDENTIAL_COLUMNS else value) for key, value in row.items()
    }


def _stored_detail_row(account_uid: str, family: str) -> dict[str, Any] | None:
    """The account's detail row as stored, credential envelopes included."""

    return _first_row(get_model_by_uid(_context(), model=detail_model_for_family(family), uid=account_uid))


def _detail_row(account_uid: str, family: str) -> dict[str, Any]:
    """The account's detail row without its credential envelopes.

    The envelopes are opaque without the keyring Secret, but nothing that answers a request needs
    them: reads that need the credentials decrypt them inside ``src.account.services`` and never
    hand them to a response.
    """

    return _public_detail(_stored_detail_row(account_uid, family))


def _serialize_account(
    row: Mapping[str, Any], detail: Mapping[str, Any] | None = None
) -> AccountResponse:
    """The account response; ``detail`` is its public detail row when the caller already has it."""

    account_uid = str(row["uid"])
    family = account_family_from_row(row)
    if detail is None:
        detail = _detail_row(account_uid, family)
    owner = registered_owner(detail)
    return AccountResponse(
        uid=account_uid,
        account_uid=account_uid,
        unique_identifier=str(row["unique_identifier"]),
        account_name=str(row["account_name"]),
        account_family=family,
        is_paper=bool(row.get("is_paper", False)),
        account_is_active=bool(row.get("account_is_active", False)),
        api_key_fingerprint=detail.get("api_key_fingerprint"),
        has_credentials=detail_row_has_credentials(detail),
        credentials_updated_at=detail.get("credentials_updated_at"),
        credentials_updated_by_user_uid=detail.get("credentials_updated_by_user_uid"),
        owner=(
            {"gateway_uid": owner.gateway_uid, "user_uid": owner.user_uid} if owner else None
        ),
        can_trade=detail.get("can_trade"),
        snapshot_time=detail.get("update_time"),
    )


def _account_dict(account: Any) -> dict[str, Any]:
    return account.model_dump(mode="python")


def _get_account_row(account_uid: str) -> dict[str, Any] | None:
    from msm.api.accounts import Account

    account = Account.get_by_uid(account_uid)
    row = _account_dict(account) if account is not None else None
    return row if row is not None and is_binance_account_row(row) else None


def _canonical_uid(value: Any) -> str | None:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def _requested_uids(account_uids: Iterable[str]) -> dict[str, str]:
    """Each requested value and its canonical uid; a value that is not a UUID names no account."""

    return {value: uid for value in account_uids if (uid := _canonical_uid(value)) is not None}


def _get_account_rows(account_uids: Iterable[str]) -> dict[str, dict[str, Any]]:
    """The Binance ``Account`` rows among ``account_uids``, keyed as given, in one Markets row call."""

    from msm.api.accounts import Account

    requested = _requested_uids(account_uids)
    uids = sorted(set(requested.values()))
    if not uids:
        return {}
    rows = (_account_dict(account) for account in Account.filter(uid__in=uids, limit=len(uids)))
    by_uid = {str(row["uid"]): row for row in rows if is_binance_account_row(row)}
    return {value: by_uid[uid] for value, uid in requested.items() if uid in by_uid}


def _stored_detail_rows(family: str, account_uids: Iterable[str]) -> dict[str, dict[str, Any]]:
    """The stored detail rows of one family's accounts, keyed as given, in one select."""

    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    requested = _requested_uids(account_uids)
    uids = sorted(set(requested.values()))
    if not uids:
        return {}
    detail_model = detail_model_for_family(family)
    statement = select(detail_model).where(
        detail_model.account_uid.in_([uuid.UUID(uid) for uid in uids])
    )
    context = _context()
    operation = compile_markets_statement(statement, context=context, operation="select")
    rows = operation_result_rows(execute_markets_operation(operation, context=context))
    by_uid = {str(row["account_uid"]): dict(row) for row in rows}
    return {value: by_uid[uid] for value, uid in requested.items() if uid in by_uid}


def read_registration(account_uid: str) -> AccountRegistration | None:
    """The account's registration: one Markets row call and one read of its detail table."""

    row = _get_account_row(account_uid)
    if row is None:
        return None
    return AccountRegistration(
        account=row, stored_detail=_stored_detail_row(account_uid, account_family_from_row(row))
    )


def read_registrations(account_uids: Iterable[str]) -> dict[str, AccountRegistration]:
    """Every registered account among ``account_uids``, keyed as given, in one batch.

    One Markets row call reads the accounts and one select per detail table reads their detail
    rows, however many accounts are named. An unknown account is absent from the answer.
    """

    rows = _get_account_rows(account_uids)
    uids_by_family: dict[str, list[str]] = {}
    for uid, row in rows.items():
        uids_by_family.setdefault(account_family_from_row(row), []).append(uid)
    details: dict[str, dict[str, Any]] = {}
    for family, uids in uids_by_family.items():
        details.update(_stored_detail_rows(family, uids))
    return {
        uid: AccountRegistration(account=row, stored_detail=details.get(uid))
        for uid, row in rows.items()
    }


def _registered_account_uids(owner: AccountOwner | None = None) -> list[str]:
    """Every account that has a Binance detail row, from this connector's own tables.

    ``owner`` keeps only the rows recorded for that exact owner pair (ADR 0022).
    """

    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    from src.account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )

    context = _context()
    account_uids: set[str] = set()
    for detail_model in (BinanceSpotAccountDetails, BinanceFuturesAccountDetail):
        statement = select(detail_model.account_uid.label("account_uid"))
        if owner is not None:
            statement = statement.where(
                getattr(detail_model, OWNER_GATEWAY_COLUMN) == owner.gateway_uid,
                getattr(detail_model, OWNER_USER_COLUMN) == owner.user_uid,
            )
        operation = compile_markets_statement(
            statement,
            context=context,
            operation="select",
        )
        rows = operation_result_rows(execute_markets_operation(operation, context=context))
        account_uids.update(str(row["account_uid"]) for row in rows)
    return sorted(account_uids)


def _update_account(account_uid: str, **changes: Any) -> dict[str, Any] | None:
    from msm.api.accounts import Account

    updated = Account.update(account_uid, changes)
    return _account_dict(updated) if updated is not None else None


def _request_credentials(api_key: Any, api_secret: Any) -> BinanceCredentials:
    return BinanceCredentials(
        api_key=api_key.get_secret_value(),
        api_secret=api_secret.get_secret_value(),
    )


def list_accounts(
    *,
    limit: int,
    offset: int,
    search: str | None,
    active: bool | None,
    is_paper: bool | None,
    ordering: str,
    owner: AccountOwner | None = None,
):
    from msm.api.accounts import Account

    account_uids = _registered_account_uids(owner=owner)
    accounts = Account.filter(uid__in=account_uids, limit=len(account_uids)) if account_uids else []
    rows = [_account_dict(account) for account in accounts]
    rows = [row for row in rows if is_binance_account_row(row)]
    needle = (search or "").strip().casefold()
    if needle:
        rows = [
            row
            for row in rows
            if any(
                needle in str(row.get(field) or "").casefold()
                for field in ("uid", "account_name", "unique_identifier")
            )
        ]
    if active is not None:
        rows = [row for row in rows if bool(row.get("account_is_active")) is active]
    if is_paper is not None:
        rows = [row for row in rows if bool(row.get("is_paper")) is is_paper]
    key = ordering.removeprefix("-")
    rows.sort(key=lambda row: str(row.get(key) or "").casefold(), reverse=ordering.startswith("-"))
    page = rows[offset : offset + limit]
    return collection_response(
        items=[_serialize_account(row) for row in page],
        total=len(rows),
        limit=limit,
        offset=offset,
    )


def _registration_by_identifier(unique_identifier: str, family: str) -> dict[str, Any] | None:
    """The detail row already registered for this account identity, if any."""

    from msm.api.accounts import Account

    account = Account.get_by_unique_identifier(unique_identifier)
    if account is None:
        return None
    return _detail_row(str(account.uid), family) or None


def preflight_account_registration(
    request: AccountRegistrationRequest, *, owner: AccountOwner | None = None
) -> dict[str, Any]:
    plan = plan_binance_account(
        account_family=request.account_family,
        credentials=_request_credentials(request.api_key, request.api_secret),
    )
    if owner is not None:
        existing = _registration_by_identifier(
            plan["account_unique_identifier"], plan["account_family"]
        )
        try:
            require_owner_may_register(existing, owner)
        except AccountOwnedByAnotherError as exc:
            plan.update(
                allowed=False,
                detail="The account cannot be registered.",
                blockers=[*plan.get("blockers", []), str(exc)],
            )
    return plan


def create_account_registration(
    request: AccountRegistrationRequest, *, owner: AccountOwner | None = None
) -> AccountResponse:
    """Register the account and answer from Markets' account row and the detail values written."""

    result = register_binance_account(
        account_family=request.account_family,
        credentials=_request_credentials(request.api_key, request.api_secret),
        account_name=request.account_name,
        is_paper=False,
        acting_user_uid=acting_user_uid(),
        owner=owner,
    )
    return _serialize_account(result.account, result.detail)


def require_registration_access(
    registration: AccountRegistration | None, owner: AccountOwner
) -> None:
    """Answer 404 unless an external person's call names that person's own account (ADR 0022).

    Calls for a Main Sequence user are unchanged. An account the external person does not own
    gets the same answer as a missing one, before Binance is called.
    """

    if owner.is_external and (
        registration is None or registered_owner(registration.detail) != owner
    ):
        raise not_found("Account registration not found.")


def require_account_access(account_uid: str, owner: AccountOwner) -> AccountRegistration | None:
    """Check one account's access (ADR 0022) and return the registration the check read.

    A call for a Main Sequence user reads nothing and returns ``None``; an external person's call
    reads the registration once, so the route can reuse it.
    """

    if not owner.is_external:
        return None
    registration = read_registration(account_uid)
    require_registration_access(registration, owner)
    return registration


def require_accounts_access(
    account_uids: Iterable[str],
    owner: AccountOwner,
    *,
    registrations: Mapping[str, AccountRegistration] | None = None,
) -> None:
    """Check every account's access; ``registrations`` is the batch read when the caller has it."""

    if not owner.is_external:
        return
    account_uids = list(account_uids)
    if registrations is None:
        registrations = read_registrations(account_uids)
    for account_uid in account_uids:
        require_registration_access(registrations.get(account_uid), owner)


def require_path_account_access(account_uid: str) -> AccountRegistration | None:
    """Route dependency for the routes under ``/v1/accounts/{account_uid}/``.

    FastAPI runs it once per request, so a route that also declares it receives the registration
    the check read.
    """

    return require_account_access(account_uid, acting_owner())


def log_account_action(action: str, *, owner: AccountOwner, account_uid: str | None) -> None:
    """Record who an account action was for; the owner pair is public, keys never appear."""

    logger.info(
        "Account %s.",
        action,
        extra={
            "account_uid": account_uid,
            "owner_gateway_uid": owner.gateway_uid,
            "owner_user_uid": owner.user_uid,
        },
    )


def get_account(account_uid: str) -> AccountResponse | None:
    row = _get_account_row(account_uid)
    return _serialize_account(row) if row is not None else None


def update_account_registration(
    account_uid: str,
    request: AccountUpdateRequest,
) -> AccountResponse:
    row = _get_account_row(account_uid)
    if row is None:
        raise LookupError(f"Binance account registration {account_uid} does not exist.")
    changes = request.model_dump(exclude_unset=True)
    changes.pop("api_key", None)
    changes.pop("api_secret", None)
    if request.api_key is not None and request.api_secret is not None:
        family = account_family_from_row(row)
        credentials = _request_credentials(request.api_key, request.api_secret)
        plan = plan_binance_account(account_family=family, credentials=credentials)
        if plan["account_unique_identifier"] != row["unique_identifier"]:
            raise ValueError(
                "The new API key resolves to a different Binance account identity. "
                "Register it as a new account instead of changing this registration."
            )
        store_account_credentials(
            account_uid=account_uid,
            account_family=family,
            credentials=credentials,
            acting_user_uid=acting_user_uid(),
            context=_context(),
        )
    if changes:
        updated = _update_account(account_uid, **changes)
        if updated is None:
            raise RuntimeError("Updated account could not be read back.")
        row = updated
    return _serialize_account(row)


def _sync(
    account_uid: str, registration: AccountRegistration | None
) -> tuple[AccountRegistration, AccountRegistrationResult]:
    """Capture the account's holdings, reading its registration only when the caller has not."""

    if registration is None:
        registration = read_registration(account_uid)
    if registration is None:
        raise LookupError(f"Binance account registration {account_uid} does not exist.")
    result = sync_binance_account(
        account=registration.account,
        detail_row=registration.stored_detail,
        context=_context(),
    )
    return registration, result


def _capture_result(result: AccountRegistrationResult) -> dict[str, Any]:
    return {
        "account_uid": result.account_uid,
        "holdings_set_uid": result.holdings_set_uid,
        "time_index": result.snapshot_time,
        "holdings_rows": result.holdings_rows,
        "unresolved_symbols": [],
    }


def refresh_account_registration(
    account_uid: str, *, registration: AccountRegistration | None = None
) -> tuple[AccountResponse, dict[str, Any]]:
    """Capture the holdings and answer the account as now stored, without reading it back."""

    registration, result = _sync(account_uid, registration)
    account = _serialize_account(result.account, {**registration.detail, **result.detail})
    return account, _capture_result(result)


def remove_account_registration(account_uid: str) -> dict[str, Any]:
    """Delete the account's stored keys and deactivate it; its holdings history stays.

    The keys go first, so a removal that fails half way never leaves an inactive account that still
    holds them. Registering the same key again reactivates the same ``Account``, whose identifier
    comes from the key's fingerprint and the family.
    """

    row = _get_account_row(account_uid)
    if row is None:
        raise LookupError(f"Binance account registration {account_uid} does not exist.")
    delete_account_credentials(
        account_uid=account_uid,
        account_family=account_family_from_row(row),
        acting_user_uid=acting_user_uid(),
        context=_context(),
    )
    _update_account(account_uid, account_is_active=False)
    return {
        "account_uid": account_uid,
        "removed": True,
        "credentials_deleted": True,
        "account_deactivated": True,
        "holdings_retained": True,
    }


def holdings_preflight(account_uid: str, registration: AccountRegistration | None) -> dict[str, Any]:
    """Whether the account, as already read (``None`` when unregistered), can capture holdings."""

    blockers: list[str] = []
    if registration is None:
        blockers.append(f"Binance account registration {account_uid} does not exist.")
    elif not detail_row_has_credentials(registration.detail):
        blockers.append(
            f"Binance account {account_uid} has no stored credentials. Store its api_key and "
            "api_secret (PATCH /v1/accounts/{uid}) before capturing holdings."
        )
    return {
        "allowed": not blockers,
        "detail": (
            "The account is ready for holdings capture."
            if not blockers
            else "The account is not ready for holdings capture."
        ),
        "matched_count": 0 if registration is None else 1,
        "blockers": blockers,
        "warnings": [],
    }


def preflight_holdings(account_uid: str) -> dict[str, Any]:
    return holdings_preflight(account_uid, read_registration(account_uid))


def capture_holdings(
    account_uid: str, *, registration: AccountRegistration | None = None
) -> dict[str, Any]:
    """Capture the account's holdings; ``registration`` is the one the caller already read."""

    _, result = _sync(account_uid, registration)
    return _capture_result(result)
