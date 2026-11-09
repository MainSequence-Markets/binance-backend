from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Response
from msm.api.http import BulkActionPreflightResponse

from ..errors import api_http_error, bad_request, not_found
from ..identity import request_user_uid
from ..schemas import (
    AccountRegistrationRequest,
    AccountResponse,
    AccountSyncOperationResponse,
    AccountUpdateRequest,
    BulkActionRequest,
    ResourceCollection,
    ResourceDiscoveryResponse,
)
from ..services.account_sync import sync_account
from ..services.accounts import (
    capture_holdings,
    create_account_registration,
    get_account,
    list_accounts,
    preflight_account_registration,
    preflight_holdings,
    refresh_account_registration,
    remove_account_registration,
    update_account_registration,
)
from ..services.common import resource_discovery, validate_ordering, validate_page_window

router = APIRouter(prefix="/v1/accounts", tags=["Accounts"])


@router.get("", response_model=ResourceCollection)
def accounts_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
    active: bool | None = None,
    is_paper: bool | None = None,
    ordering: str = "account_name",
) -> ResourceCollection:
    validate_page_window(limit=limit, offset=offset)
    validate_ordering(ordering, allowed_fields={"account_name", "unique_identifier"})
    try:
        return list_accounts(
            limit=limit,
            offset=offset,
            search=search,
            active=active,
            is_paper=is_paper,
            ordering=ordering,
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
        filterable_fields=["account_is_active", "is_paper"],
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
    try:
        return preflight_account_registration(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("", response_model=AccountResponse, status_code=201)
def account_create(request: AccountRegistrationRequest = Body(...)) -> AccountResponse:
    try:
        return create_account_registration(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/actions/remove/preflight", response_model=BulkActionPreflightResponse)
def accounts_remove_preflight(request: BulkActionRequest = Body(...)) -> dict[str, Any]:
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
    try:
        return {"results": [remove_account_registration(uid) for uid in request.selection.uids]}
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post(
    "/actions/capture-holdings/preflight",
    response_model=BulkActionPreflightResponse,
)
def accounts_capture_holdings_preflight(
    request: BulkActionRequest = Body(...),
) -> dict[str, Any]:
    if request.options:
        raise bad_request("Capture holdings accepts no options.")
    results = [preflight_holdings(uid) for uid in request.selection.uids]
    blockers = [blocker for result in results for blocker in result["blockers"]]
    return {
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


@router.post("/actions/capture-holdings", response_model=dict[str, Any])
def accounts_capture_holdings(request: BulkActionRequest = Body(...)) -> dict[str, Any]:
    preflight = accounts_capture_holdings_preflight(request)
    if not preflight["allowed"]:
        raise HTTPException(status_code=409, detail=preflight)
    try:
        return {"results": [capture_holdings(uid) for uid in request.selection.uids]}
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/{account_uid}", response_model=AccountResponse)
def account_get(account_uid: str) -> AccountResponse:
    account = get_account(account_uid)
    if account is None:
        raise not_found("Account registration not found.")
    return account


@router.patch("/{account_uid}", response_model=AccountResponse)
def account_update(account_uid: str, request: AccountUpdateRequest = Body(...)) -> AccountResponse:
    try:
        return update_account_registration(account_uid, request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.delete("/{account_uid}", response_model=dict[str, Any])
def account_delete(account_uid: str) -> dict[str, Any]:
    try:
        return remove_account_registration(account_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post("/{account_uid}/actions/refresh", response_model=AccountResponse)
def account_refresh(account_uid: str) -> AccountResponse:
    try:
        account, _ = refresh_account_registration(account_uid)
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
    owner_uid = request_user_uid()
    try:
        return sync_account(account_uid, owner_uid=owner_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc
