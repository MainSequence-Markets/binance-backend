from __future__ import annotations

import copy
import datetime as dt
import threading
import uuid
from typing import Any

from msm.api.base import operation_result_rows
from msm.repositories.crud import get_model_by_uid, search_model
from msm.services import get_asset_record, list_asset_rows_response

from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
from src.registration.single_asset import (
    SingleAssetRegistrationRequest,
    execute_single_asset_registration,
    plan_single_asset_registration,
)

from ..errors import api_http_error
from ..schemas import (
    AssetRegistrationExecuteResponse,
    AssetRegistrationOperationResponse,
    AssetRegistrationPlanResponse,
    AssetRegistrationRequest,
)
from .common import collection_response, json_safe

_OPERATIONS: dict[str, dict[str, Any]] = {}
_OPERATIONS_LOCK = threading.Lock()


def _context():
    from msm.bootstrap import get_runtime

    return get_runtime().context


def _asset_rows() -> list[dict[str, Any]]:
    details = operation_result_rows(
        search_model(_context(), model=BinanceAssetCharacteristicsTable, limit=500)
    )
    details_by_uid = {str(row["asset_uid"]): row for row in details}
    assets = list_asset_rows_response(_context(), limit=500, offset=0)["results"]
    suffixes = (
        "__BINANCE",
        "__BINANCE_FUTURES",
        "__BINANCE_OPTIONS",
        "__BINANCE_COIN_FUTURES",
    )
    return [
        {
            **asset,
            "asset_family": details_by_uid.get(str(asset["uid"]), {}).get("asset_family"),
            "asset_kind": details_by_uid.get(str(asset["uid"]), {}).get("asset_kind"),
            "binance_symbol": details_by_uid.get(str(asset["uid"]), {}).get("binance_symbol"),
            "display_symbol": details_by_uid.get(str(asset["uid"]), {}).get("display_symbol"),
            "venue": details_by_uid.get(str(asset["uid"]), {}).get("venue"),
            "market_type": details_by_uid.get(str(asset["uid"]), {}).get("market_type"),
            "status": details_by_uid.get(str(asset["uid"]), {}).get("status"),
            "last_seen_at": details_by_uid.get(str(asset["uid"]), {}).get("last_seen_at"),
        }
        for asset in assets
        if str(asset.get("unique_identifier") or "").endswith(suffixes)
    ]


def list_assets(*, limit: int, offset: int, search: str | None, ordering: str):
    rows = _asset_rows()
    normalized_search = (search or "").strip().casefold()
    if normalized_search:
        rows = [
            row
            for row in rows
            if any(
                normalized_search in str(row.get(field) or "").casefold()
                for field in (
                    "uid",
                    "unique_identifier",
                    "binance_symbol",
                    "display_symbol",
                    "asset_type",
                )
            )
        ]
    key = ordering.removeprefix("-")
    rows.sort(key=lambda row: str(row.get(key) or "").casefold(), reverse=ordering.startswith("-"))
    return collection_response(
        items=rows[offset : offset + limit],
        total=len(rows),
        limit=limit,
        offset=offset,
    )


def get_asset(asset_uid: str) -> dict[str, Any] | None:
    asset = get_asset_record(_context(), uid=asset_uid)
    suffixes = (
        "__BINANCE",
        "__BINANCE_FUTURES",
        "__BINANCE_OPTIONS",
        "__BINANCE_COIN_FUTURES",
    )
    if asset is None or not str(asset.get("unique_identifier") or "").endswith(suffixes):
        return None
    detail_rows = operation_result_rows(
        get_model_by_uid(_context(), model=BinanceAssetCharacteristicsTable, uid=asset_uid)
    )
    return json_safe({**asset, **(detail_rows[0] if detail_rows else {})})


def _single_request(
    request: AssetRegistrationRequest, symbol: str
) -> SingleAssetRegistrationRequest:
    return SingleAssetRegistrationRequest(
        asset_class=request.asset_class,
        symbol=symbol,
        attach_pricing_details=request.attach_pricing_details,
    )


def plan_assets(request: AssetRegistrationRequest) -> AssetRegistrationPlanResponse:
    results = [
        plan_single_asset_registration(
            _single_request(request, symbol),
            timeout=request.timeout,
        )
        for symbol in request.symbols
    ]
    blockers = [
        f"{result['symbol']}: {blocker}"
        for result in results
        for blocker in result.get("blockers", [])
    ]
    return AssetRegistrationPlanResponse(
        request=request,
        can_register=not blockers,
        results=results,
        blockers=blockers,
    )


def execute_assets(request: AssetRegistrationRequest) -> AssetRegistrationExecuteResponse:
    results = [
        execute_single_asset_registration(
            _single_request(request, symbol),
            timeout=request.timeout,
        )
        for symbol in request.symbols
    ]
    return AssetRegistrationExecuteResponse(
        request=request,
        results=results,
        created_asset_count=sum(
            len(result["created_asset_uids_by_unique_identifier"]) for result in results
        ),
        existing_asset_count=sum(
            len(result["existing_asset_uids_by_unique_identifier"]) for result in results
        ),
    )


def _operation_model(operation: dict[str, Any]) -> AssetRegistrationOperationResponse:
    return AssetRegistrationOperationResponse.model_validate(
        {key: value for key, value in operation.items() if key != "owner_uid"}
    )


def start_operation(
    *, action: str, request: AssetRegistrationRequest, owner_uid: str | None
) -> AssetRegistrationOperationResponse:
    now = dt.datetime.now(dt.timezone.utc)
    operation_uid = str(uuid.uuid4())
    operation = {
        "operation_uid": operation_uid,
        "owner_uid": owner_uid,
        "action": action,
        "status": "queued",
        "current_step": "queued",
        "steps": [
            {"key": "prepare", "label": "Prepare", "status": "pending"},
            {"key": action, "label": action.title(), "status": "pending"},
            {"key": "finalize", "label": "Finalize", "status": "pending"},
        ],
        "request": request.model_dump(mode="json"),
        "result": None,
        "error": None,
        "created_at": now,
        "started_at": None,
        "updated_at": now,
        "completed_at": None,
        "poll_after_ms": 500,
    }
    with _OPERATIONS_LOCK:
        _OPERATIONS[operation_uid] = operation
    return _operation_model(operation)


def run_operation(
    operation_uid: str,
    *,
    action: str,
    request: AssetRegistrationRequest,
) -> None:
    started = dt.datetime.now(dt.timezone.utc)
    with _OPERATIONS_LOCK:
        operation = _OPERATIONS[operation_uid]
        operation.update(
            status="running",
            current_step=action,
            started_at=started,
            updated_at=started,
        )
        operation["steps"][0]["status"] = "succeeded"
        operation["steps"][1]["status"] = "running"
    try:
        result = plan_assets(request) if action == "plan" else execute_assets(request)
    except Exception as exc:
        finished = dt.datetime.now(dt.timezone.utc)
        http_error = api_http_error(exc)
        detail = http_error.detail if isinstance(http_error.detail, dict) else {}
        error = {
            "code": str(detail.get("code") or "dependency_unavailable"),
            "message": str(
                detail.get("message")
                or "The operation could not be completed by a required service."
            ),
            "retryable": bool(detail.get("retryable", http_error.status_code >= 500)),
        }
        with _OPERATIONS_LOCK:
            operation.update(
                status="failed",
                current_step=action,
                error=error,
                updated_at=finished,
                completed_at=finished,
            )
            operation["steps"][1]["status"] = "failed"
            operation["steps"][1]["completed_at"] = finished
        return

    finished = dt.datetime.now(dt.timezone.utc)
    with _OPERATIONS_LOCK:
        operation.update(
            status="succeeded",
            current_step=None,
            result=result.model_dump(mode="json"),
            updated_at=finished,
            completed_at=finished,
        )
        operation["steps"][1]["status"] = "succeeded"
        operation["steps"][1]["completed_at"] = finished
        operation["steps"][2]["status"] = "succeeded"
        operation["steps"][2]["started_at"] = finished
        operation["steps"][2]["completed_at"] = finished


def get_operation(
    operation_uid: str, *, owner_uid: str | None
) -> AssetRegistrationOperationResponse:
    with _OPERATIONS_LOCK:
        operation = _OPERATIONS.get(operation_uid)
        if operation is None or operation["owner_uid"] != owner_uid:
            raise LookupError(f"Asset registration operation {operation_uid} does not exist.")
        snapshot = copy.deepcopy(operation)
    return _operation_model(snapshot)
