from __future__ import annotations

from typing import Any

from msm.api.base import operation_result_rows
from msm.repositories.crud import get_model_by_uid
from msm.services import get_account_by_uid, list_account_rows_response, update_account

from src.account import BINANCE_USDM_FUTURES_ACCOUNT_FAMILY
from src.account.services import plan_binance_account, register_binance_account

from ..schemas import AccountRegistrationRequest, AccountResponse, AccountUpdateRequest
from .common import collection_response


def _context():
    from msm.bootstrap import get_runtime

    return get_runtime().context


def _first_row(result: Any) -> dict[str, Any] | None:
    rows = operation_result_rows(result)
    return rows[0] if rows else None


def _is_binance_account(row: dict[str, Any]) -> bool:
    metadata = row.get("metadata_json") or {}
    identifier = str(row.get("unique_identifier") or "")
    return metadata.get("provider") == "binance" or identifier.endswith(
        ("__BINANCE", "__BINANCE_FUTURES")
    )


def _account_family(row: dict[str, Any]) -> str:
    metadata = row.get("metadata_json") or {}
    family = metadata.get("account_family")
    if family:
        return str(family)
    return (
        BINANCE_USDM_FUTURES_ACCOUNT_FAMILY
        if str(row.get("unique_identifier") or "").endswith("__BINANCE_FUTURES")
        else "spot"
    )


def _detail_row(account_uid: str, family: str) -> dict[str, Any]:
    from src.account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )

    model = (
        BinanceFuturesAccountDetail
        if family == BINANCE_USDM_FUTURES_ACCOUNT_FAMILY
        else BinanceSpotAccountDetails
    )
    return _first_row(get_model_by_uid(_context(), model=model, uid=account_uid)) or {}


def _serialize_account(row: dict[str, Any]) -> AccountResponse:
    account_uid = str(row["uid"])
    family = _account_family(row)
    metadata = row.get("metadata_json") or {}
    references = metadata.get("credential_references") or {}
    detail = _detail_row(account_uid, family)
    return AccountResponse(
        uid=account_uid,
        account_uid=account_uid,
        unique_identifier=str(row["unique_identifier"]),
        account_name=str(row["account_name"]),
        account_family=family,
        is_paper=bool(row.get("is_paper", False)),
        account_is_active=bool(row.get("account_is_active", False)),
        api_key_secret_name=references.get("api_key_secret_name"),
        api_secret_secret_name=references.get("api_secret_secret_name"),
        can_trade=detail.get("can_trade"),
        snapshot_time=detail.get("update_time"),
    )


def _get_account_row(account_uid: str) -> dict[str, Any] | None:
    row = _first_row(get_account_by_uid(_context(), uid=account_uid))
    return row if row is not None and _is_binance_account(row) else None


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
    rows = [row for row in response["results"] if _is_binance_account(row)]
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


def list_secret_references(*, limit: int, offset: int, search: str | None):
    import mainsequence.client as msc

    search_term = (search or "").strip().casefold()
    names = sorted(
        {
            secret.name.strip()
            for secret in msc.Secret.filter()
            if secret.name.strip() and (not search_term or search_term in secret.name.casefold())
        }
    )
    return collection_response(
        items=[{"name": name} for name in names[offset : offset + limit]],
        total=len(names),
        limit=limit,
        offset=offset,
    )


def preflight_account_registration(request: AccountRegistrationRequest) -> dict[str, Any]:
    return plan_binance_account(
        account_family=request.account_family,
        api_key_secret_name=request.api_key_secret_name,
        api_secret_secret_name=request.api_secret_secret_name,
    )


def create_account_registration(request: AccountRegistrationRequest) -> AccountResponse:
    result = register_binance_account(
        account_family=request.account_family,
        account_name=request.account_name,
        is_paper=False,
        api_key_secret_name=request.api_key_secret_name,
        api_secret_secret_name=request.api_secret_secret_name,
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
    metadata = dict(row.get("metadata_json") or {})
    references = dict(metadata.get("credential_references") or {})
    references_changed = False
    for field in ("api_key_secret_name", "api_secret_secret_name"):
        if field in changes:
            references[field] = changes.pop(field)
            references_changed = True
    if references_changed:
        api_key_name = references.get("api_key_secret_name")
        api_secret_name = references.get("api_secret_secret_name")
        if not api_key_name or not api_secret_name:
            raise ValueError("Both credential Secret references are required.")
        plan = plan_binance_account(
            account_family=_account_family(row),
            api_key_secret_name=str(api_key_name),
            api_secret_secret_name=str(api_secret_name),
        )
        if plan["account_unique_identifier"] != row["unique_identifier"]:
            raise ValueError(
                "The new API key resolves to a different Binance account identity. "
                "Register it as a new account instead of changing this registration."
            )
    if references:
        metadata["credential_references"] = references
        changes["metadata_json"] = metadata
    updated = _first_row(update_account(_context(), uid=account_uid, **changes))
    if updated is None:
        raise RuntimeError("Updated account could not be read back.")
    return _serialize_account(updated)


def _registration_references(row: dict[str, Any]) -> tuple[str, str]:
    references = (row.get("metadata_json") or {}).get("credential_references") or {}
    api_key_name = references.get("api_key_secret_name")
    api_secret_name = references.get("api_secret_secret_name")
    if not api_key_name or not api_secret_name:
        raise ValueError(
            "This registration has no stored Secret references. Update both credential references "
            "before refreshing it through the API."
        )
    return str(api_key_name), str(api_secret_name)


def refresh_account_registration(account_uid: str) -> tuple[AccountResponse, dict[str, Any]]:
    row = _get_account_row(account_uid)
    if row is None:
        raise LookupError(f"Binance account registration {account_uid} does not exist.")
    api_key_name, api_secret_name = _registration_references(row)
    result = register_binance_account(
        account_family=_account_family(row),
        account_name=str(row["account_name"]),
        is_paper=bool(row.get("is_paper", False)),
        api_key_secret_name=api_key_name,
        api_secret_secret_name=api_secret_name,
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
    else:
        try:
            _registration_references(row)
        except ValueError as exc:
            blockers.append(str(exc))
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
