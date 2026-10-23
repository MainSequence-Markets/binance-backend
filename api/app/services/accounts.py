from __future__ import annotations

from typing import Any

from msm.api.base import operation_result_rows
from msm.repositories.crud import get_model_by_uid
from msm.services import get_account_by_uid, list_account_rows_response, update_account

from src.account.binance_account_details import CREDENTIAL_COLUMNS
from src.account.services import (
    BinanceCredentials,
    account_family_from_row,
    detail_row_has_credentials,
    is_binance_account_row,
    plan_binance_account,
    refresh_binance_account,
    register_binance_account,
    store_account_credentials,
)

from ..identity import acting_user_uid
from ..schemas import AccountRegistrationRequest, AccountResponse, AccountUpdateRequest
from .common import collection_response


def _context():
    from msm.bootstrap import get_runtime

    return get_runtime().context


def _first_row(result: Any) -> dict[str, Any] | None:
    rows = operation_result_rows(result)
    return rows[0] if rows else None


def _detail_row(account_uid: str, family: str) -> dict[str, Any]:
    """The account's detail row without its credential envelopes.

    The envelopes are opaque without the keyring Secret, but nothing in this module needs them:
    reads that need the credentials decrypt them inside ``src.account.services`` and never hand
    them to a response.
    """

    from src.account.services import _detail_model

    row = _first_row(get_model_by_uid(_context(), model=detail_model_for_family(family), uid=account_uid))
    if row is None:
        return {}
    return {
        key: (bool(value) if key in CREDENTIAL_COLUMNS else value) for key, value in row.items()
    }


def _serialize_account(row: dict[str, Any]) -> AccountResponse:
    account_uid = str(row["uid"])
    family = account_family_from_row(row)
    detail = _detail_row(account_uid, family)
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
        can_trade=detail.get("can_trade"),
        snapshot_time=detail.get("update_time"),
    )


def _get_account_row(account_uid: str) -> dict[str, Any] | None:
    row = _first_row(get_account_by_uid(_context(), uid=account_uid))
    return row if row is not None and is_binance_account_row(row) else None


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
):
    response = list_account_rows_response(
        _context(),
        search=search or "",
        limit=500,
        offset=0,
    )
    rows = [row for row in response["results"] if is_binance_account_row(row)]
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


def preflight_account_registration(request: AccountRegistrationRequest) -> dict[str, Any]:
    return plan_binance_account(
        account_family=request.account_family,
        credentials=_request_credentials(request.api_key, request.api_secret),
    )


def create_account_registration(request: AccountRegistrationRequest) -> AccountResponse:
    result = register_binance_account(
        account_family=request.account_family,
        credentials=_request_credentials(request.api_key, request.api_secret),
        account_name=request.account_name,
        is_paper=False,
        acting_user_uid=acting_user_uid(),
    )
    account = get_account(result.account_uid)
    if account is None:
        raise RuntimeError("Registered account could not be read back.")
    return account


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
        updated = _first_row(update_account(_context(), uid=account_uid, **changes))
        if updated is None:
            raise RuntimeError("Updated account could not be read back.")
        row = updated
    return _serialize_account(row)


def refresh_account_registration(account_uid: str) -> tuple[AccountResponse, dict[str, Any]]:
    row = _get_account_row(account_uid)
    if row is None:
        raise LookupError(f"Binance account registration {account_uid} does not exist.")
    result = refresh_binance_account(
        account_uid=account_uid,
        account_family=account_family_from_row(row),
        account_name=str(row["account_name"]),
        is_paper=bool(row.get("is_paper", False)),
        context=_context(),
    )
    account = get_account(account_uid)
    if account is None:
        raise RuntimeError("Refreshed account could not be read back.")
    return account, {
        "account_uid": result.account_uid,
        "holdings_set_uid": result.holdings_set_uid,
        "time_index": result.snapshot_time,
        "holdings_rows": result.holdings_rows,
        "unresolved_symbols": [],
    }


def remove_account_registration(account_uid: str) -> dict[str, Any]:
    row = _get_account_row(account_uid)
    if row is None:
        raise LookupError(f"Binance account registration {account_uid} does not exist.")
    update_account(_context(), uid=account_uid, account_is_active=False)
    return {
        "account_uid": account_uid,
        "removed": True,
        "account_deactivated": True,
        "holdings_retained": True,
    }


def preflight_holdings(account_uid: str) -> dict[str, Any]:
    row = _get_account_row(account_uid)
    blockers: list[str] = []
    if row is None:
        blockers.append(f"Binance account registration {account_uid} does not exist.")
    elif not detail_row_has_credentials(_detail_row(account_uid, account_family_from_row(row))):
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
        "matched_count": 0 if row is None else 1,
        "blockers": blockers,
        "warnings": [],
    }


def capture_holdings(account_uid: str) -> dict[str, Any]:
    _, result = refresh_account_registration(account_uid)
    return result
