from __future__ import annotations

from typing import Any

from msm.api.base import operation_result_rows
from msm.api.http import (
    InMemoryOperationStore,
    ObservableOperation,
    OperationError,
    OperationNotFoundError,
)
from msm.repositories.crud import get_model_by_uid, search_model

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

_OPERATIONS = InMemoryOperationStore[AssetRegistrationRequest, dict[str, Any]]()


def _context():
    from msm.bootstrap import get_runtime

    return get_runtime().context


_BINANCE_SUFFIXES = (
    "__BINANCE",
    "__BINANCE_FUTURES",
    "__BINANCE_OPTIONS",
    "__BINANCE_COIN_FUTURES",
)
_ASSET_LIST_LIMIT = 500


def _binance_asset_rows() -> list[dict[str, Any]]:
    """Binance Assets from Markets: one row call filtered on the identifier suffix."""

    from msm.api.assets import Asset

    assets = Asset.filter(
        unique_identifier_contains="__BINANCE",
        order_by="unique_identifier",
        limit=_ASSET_LIST_LIMIT,
    )
    return [asset.model_dump(mode="json") for asset in assets]


def _asset_rows() -> list[dict[str, Any]]:
    """Binance Assets (Markets API) merged with this connector's characteristics rows."""

    details = operation_result_rows(
        search_model(_context(), model=BinanceAssetCharacteristicsTable, limit=500)
    )
    details_by_uid = {str(row["asset_uid"]): row for row in details}
    assets = _binance_asset_rows()
    suffixes = _BINANCE_SUFFIXES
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


def _currency_asset_rows() -> list[dict[str, Any]]:
    """Return only the user-maintained Stablecoins Universe membership."""

    from src.universes import (
        get_stablecoin_asset_universe,
        list_asset_universe_assets,
    )

    universe = get_stablecoin_asset_universe()
    if universe is None:
        return []
    assets = list_asset_universe_assets(universe.uid)
    rows: list[dict[str, Any]] = []
    for asset in assets:
        identifier = str(asset.get("unique_identifier") or "")
        symbol = identifier.split("__", 1)[0]
        rows.append(
            {
                **asset,
                "display_symbol": symbol,
                "binance_symbol": symbol,
                "asset_family": "currency",
                "asset_kind": "currency",
            }
        )
    return rows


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


def list_currency_assets(*, limit: int, offset: int, search: str | None):
    rows = _currency_asset_rows()
    normalized_search = (search or "").strip().casefold()
    if normalized_search:
        rows = [
            row
            for row in rows
            if normalized_search in str(row.get("unique_identifier") or "").casefold()
            or normalized_search in str(row.get("display_symbol") or "").casefold()
        ]
    rows.sort(key=lambda row: str(row.get("display_symbol") or "").casefold())
    return collection_response(
        items=rows[offset : offset + limit],
        total=len(rows),
        limit=limit,
        offset=offset,
    )


def get_asset(asset_uid: str) -> dict[str, Any] | None:
    """One Binance asset: the Markets asset detail (with its current snapshot) and its own row."""

    from src.markets_api import asset_detail

    asset = asset_detail(asset_uid)
    if asset is None or not str(asset.get("unique_identifier") or "").endswith(_BINANCE_SUFFIXES):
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


def _operation_model(
    operation: ObservableOperation[AssetRegistrationRequest, dict[str, Any]],
) -> AssetRegistrationOperationResponse:
    return AssetRegistrationOperationResponse.model_validate(operation.model_dump(mode="python"))


def start_operation(
    *, action: str, request: AssetRegistrationRequest, owner_uid: str | None
) -> AssetRegistrationOperationResponse:
    operation = _OPERATIONS.create(
        action=action,
        request=request,
        owner_uid=owner_uid,
        steps=[
            ("prepare", "Prepare"),
            (action, action.title()),
            ("finalize", "Finalize"),
        ],
    )
    return _operation_model(operation)


def run_operation(
    operation_uid: str,
    *,
    action: str,
    request: AssetRegistrationRequest,
) -> None:
    _OPERATIONS.start(operation_uid, step_key="prepare")
    _OPERATIONS.advance(operation_uid, step_key=action)
    try:
        result = plan_assets(request) if action == "plan" else execute_assets(request)
    except Exception as exc:
        http_error = api_http_error(exc)
        detail = http_error.detail if isinstance(http_error.detail, dict) else {}
        _OPERATIONS.fail(
            operation_uid,
            error=OperationError(
                code=str(detail.get("code") or "dependency_unavailable"),
                message=str(
                    detail.get("message")
                    or "The operation could not be completed by a required service."
                ),
                retryable=bool(detail.get("retryable", http_error.status_code >= 500)),
            ),
        )
        return

    _OPERATIONS.advance(operation_uid, step_key="finalize")
    _OPERATIONS.succeed(operation_uid, result=result.model_dump(mode="json"))


def get_operation(
    operation_uid: str, *, owner_uid: str | None
) -> AssetRegistrationOperationResponse:
    try:
        operation = _OPERATIONS.get(operation_uid, owner_uid=owner_uid)
    except OperationNotFoundError as exc:
        raise LookupError(f"Asset registration operation {operation_uid} does not exist.") from exc
    return _operation_model(operation)
