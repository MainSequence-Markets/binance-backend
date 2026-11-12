"""Registered Binance account API.

Every account is owned by a person pair (ADR 0022). A call for an external person, vouched for by
a caller on the allow-list, registers accounts for that person and reaches only that person's
accounts; every other call is unchanged.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Response
from msm.api.http import BulkActionPreflightResponse

from src.account.ownership import AccountOwner

from ..errors import api_http_error, bad_request, not_found
from ..identity import acting_owner
from ..schemas import (
    AccountRegistrationRequest,
    AccountResponse,
    AccountSyncOperationResponse,
    AccountUpdateRequest,
    BulkActionRequest,
    ResourceCollection,
    ResourceDiscoveryResponse,
)
from ..services.account_sync import operation_owner_key, sync_account
from ..services.accounts import (
    AccountRegistration,
    capture_holdings,
    create_account_registration,
    get_account,
    holdings_preflight,
    list_accounts,
    log_account_action,
    preflight_account_registration,
    read_registrations,
    refresh_account_registration,
    remove_account_registration,
    require_account_access,
    require_accounts_access,
    update_account_registration,
)
from ..services.common import (
    collection_response,
    resource_discovery,
    validate_ordering,
    validate_page_window,
)

router = APIRouter(prefix="/v1/accounts", tags=["Accounts"])


@router.get("", response_model=ResourceCollection)
def accounts_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
    active: bool | None = None,
    is_paper: bool | None = None,
    ordering: str = "account_name",
    owner_gateway_uid: str | None = Query(default=None, min_length=1, max_length=64),
    owner_user_uid: str | None = Query(default=None, min_length=1, max_length=255),
) -> ResourceCollection:
    validate_page_window(limit=limit, offset=offset)
    validate_ordering(ordering, allowed_fields={"account_name", "unique_identifier"})
    if (owner_gateway_uid is None) != (owner_user_uid is None):
        raise bad_request("Filter by owner with both owner_gateway_uid and owner_user_uid.")
    owner = (
        AccountOwner(gateway_uid=owner_gateway_uid, user_uid=owner_user_uid)
        if owner_gateway_uid is not None and owner_user_uid is not None
        else None
    )
    acting = acting_owner()
    if acting.is_external:
        # An external person lists only their own accounts; a filter can only narrow that.
        if owner is not None and owner != acting:
            return collection_response(items=[], total=0, limit=limit, offset=offset)
        owner = acting
    try:
        return list_accounts(
            limit=limit,
            offset=offset,
            search=search,
            active=active,
            is_paper=is_paper,
            ordering=ordering,
            owner=owner,
        )
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/discovery", response_model=ResourceDiscoveryResponse, response_model_exclude_none=True)
def accounts_discovery() -> ResourceDiscoveryResponse:
    return resource_discovery(
        resource_id="binance-accounts",
        label="Binance Accounts",
        item_label="account",
        identity_fields=["uid"],
        searchable_fields=["account_name", "unique_identifier"],
        filterable_fields=["account_is_active", "is_paper", "owner_gateway_uid", "owner_user_uid"],
        filter_types={"account_is_active": "boolean", "is_paper": "boolean"},
        orderable_fields=["account_name", "unique_identifier"],
        columns=[
            {"id": "account_name", "header": "Account", "hideable": False},
            {"id": "unique_identifier", "header": "Identifier"},
            {"id": "account_family", "header": "Family"},
            {"id": "account_is_active", "header": "Active", "data_type": "boolean"},
            {"id": "snapshot_time", "header": "Last Refresh", "data_type": "datetime"},
        ],
        actions=[
            {
                "id": "capture-holdings",
                "label": "Capture holdings",
                "endpoint": "/actions/capture-holdings",
                "method": "POST",
                "selection_modes": ["explicit"],
                "options": [],
                "preflight_endpoint": "/actions/capture-holdings/preflight",
            },
            {
                "id": "remove",
                "label": "Remove registration",
                "endpoint": "/actions/remove",
                "method": "POST",
                "tone": "danger",
                "selection_modes": ["explicit"],
                "options": [],
                "preflight_endpoint": "/actions/remove/preflight",
            },
        ],
    )


@router.post("/registration/preflight", response_model=dict[str, Any])
def account_registration_preflight(
    request: AccountRegistrationRequest = Body(...),
) -> dict[str, Any]:
    owner = acting_owner()
    try:
        return preflight_account_registration(request, owner=owner)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("", response_model=AccountResponse, status_code=201)
def account_create(request: AccountRegistrationRequest = Body(...)) -> AccountResponse:
    # The acting owner becomes the account's owner (ADR 0022); the acting user stays the key
    # author (ADR 0021).
    owner = acting_owner()
    try:
        account = create_account_registration(request, owner=owner)
    except Exception as exc:
        raise api_http_error(exc) from exc
    log_account_action("registered", owner=owner, account_uid=account.uid)
    return account


@router.post("/actions/remove/preflight", response_model=BulkActionPreflightResponse)
def accounts_remove_preflight(request: BulkActionRequest = Body(...)) -> dict[str, Any]:
    require_accounts_access(request.selection.uids, acting_owner())
    missing = [uid for uid in request.selection.uids if get_account(uid) is None]
    return {
        "contract": "command-center.bulk_action_preflight@v1",
        "allowed": not missing,
        "detail": (
            "Stored API keys will be deleted, registrations deactivated and holdings retained."
            if not missing
            else "One or more account registrations do not exist."
        ),
        "matched_count": len(request.selection.uids) - len(missing),
        "blockers": [f"Missing account: {uid}" for uid in missing],
        "warnings": [
            "The stored API keys are deleted; registering the account again needs them.",
            "Historical holdings rows will be retained.",
        ],
    }


@router.post("/actions/remove", response_model=dict[str, Any])
def accounts_remove(request: BulkActionRequest = Body(...)) -> dict[str, Any]:
    preflight = accounts_remove_preflight(request)
    if not preflight["allowed"]:
        raise HTTPException(status_code=409, detail=preflight)
    owner = acting_owner()
    try:
        results = [remove_account_registration(uid) for uid in request.selection.uids]
    except Exception as exc:
        raise api_http_error(exc) from exc
    for uid in request.selection.uids:
        log_account_action("removed", owner=owner, account_uid=uid)
    return {"results": results}


def _capture_holdings_preflight(
    request: BulkActionRequest,
) -> tuple[dict[str, Any], dict[str, AccountRegistration]]:
    """The bulk preflight and the registrations it read: every selected account in one batch."""

    if request.options:
        raise bad_request("Capture holdings accepts no options.")
    registrations = read_registrations(request.selection.uids)
    require_accounts_access(request.selection.uids, acting_owner(), registrations=registrations)
    results = [holdings_preflight(uid, registrations.get(uid)) for uid in request.selection.uids]
    blockers = [blocker for result in results for blocker in result["blockers"]]
    preflight = {
        "contract": "command-center.bulk_action_preflight@v1",
        "allowed": not blockers,
        "detail": (
            "Selected accounts are ready for holdings capture."
            if not blockers
            else "One or more accounts are not ready for holdings capture."
        ),
        "matched_count": sum(result["matched_count"] for result in results),
        "blockers": blockers,
        "warnings": [],
        "results": results,
    }
    return preflight, registrations


@router.post(
    "/actions/capture-holdings/preflight",
    response_model=BulkActionPreflightResponse,
)
def accounts_capture_holdings_preflight(
    request: BulkActionRequest = Body(...),
) -> dict[str, Any]:
    preflight, _ = _capture_holdings_preflight(request)
    return preflight


@router.post("/actions/capture-holdings", response_model=dict[str, Any])
def accounts_capture_holdings(request: BulkActionRequest = Body(...)) -> dict[str, Any]:
    # The preflight's batch read is the only registration read: each capture reuses its account's.
    preflight, registrations = _capture_holdings_preflight(request)
    if not preflight["allowed"]:
        raise HTTPException(status_code=409, detail=preflight)
    owner = acting_owner()
    try:
        results = [
            capture_holdings(uid, registration=registrations[uid])
            for uid in request.selection.uids
        ]
    except Exception as exc:
        raise api_http_error(exc) from exc
    for uid in request.selection.uids:
        log_account_action("holdings captured", owner=owner, account_uid=uid)
    return {"results": results}


@router.get("/{account_uid}", response_model=AccountResponse)
def account_get(account_uid: str) -> AccountResponse:
    require_account_access(account_uid, acting_owner())
    account = get_account(account_uid)
    if account is None:
        raise not_found("Account registration not found.")
    return account


@router.patch("/{account_uid}", response_model=AccountResponse)
def account_update(account_uid: str, request: AccountUpdateRequest = Body(...)) -> AccountResponse:
    owner = acting_owner()
    require_account_access(account_uid, owner)
    try:
        account = update_account_registration(account_uid, request)
    except Exception as exc:
        raise api_http_error(exc) from exc
    if request.api_key is not None:
        log_account_action("keys rotated", owner=owner, account_uid=account_uid)
    return account


@router.delete("/{account_uid}", response_model=dict[str, Any])
def account_delete(account_uid: str) -> dict[str, Any]:
    owner = acting_owner()
    require_account_access(account_uid, owner)
    try:
        result = remove_account_registration(account_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc
    log_account_action("removed", owner=owner, account_uid=account_uid)
    return result


@router.post("/{account_uid}/actions/refresh", response_model=AccountResponse)
def account_refresh(account_uid: str) -> AccountResponse:
    registration = require_account_access(account_uid, acting_owner())
    try:
        account, _ = refresh_account_registration(account_uid, registration=registration)
        return account
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/{account_uid}/actions/sync", response_model=AccountSyncOperationResponse)
def account_sync(account_uid: str, response: Response) -> AccountSyncOperationResponse:
    """Capture the account's holdings now and answer with the terminal ``account_sync`` operation.

    An unknown account is 404 and an account without stored keys is 409; neither starts an
    operation. A capture that fails is a ``failed`` operation with its sanitized ``error``.
    """

    response.headers["Cache-Control"] = "no-store"
    owner = acting_owner()
    registration = require_account_access(account_uid, owner)
    try:
        operation = sync_account(
            account_uid, owner_uid=operation_owner_key(owner), registration=registration
        )
    except Exception as exc:
        raise api_http_error(exc) from exc
    log_account_action("synced", owner=owner, account_uid=account_uid)
    return operation
