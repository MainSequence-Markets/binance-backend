"""Assets application services."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from binance_connectors.assets import (
    build_binance_instrument_registration_plan,
    get_asset,
    list_assets,
    register_binance_instrument_assets,
    resolve_binance_instrument_registration_plan,
)
from binance_connectors.operations import (
    complete_asset_registration_operation,
    create_asset_registration_operation,
    fail_asset_registration_operation,
    get_asset_registration_operation,
    set_asset_registration_step,
)
from binance_connectors.venue import APIError as BinanceAPIError

from ..errors import api_http_error
from ..schemas import (
    AssetRegistrationDiscoveryResponse,
    AssetRegistrationExecuteResponse,
    AssetRegistrationOperationResponse,
    AssetRegistrationRequest,
)
from .common import collection_response, serialize_asset_mapping

ProgressCallback = Callable[[str, str, str | None], None]


def list_asset_resources(
    *,
    limit: int,
    offset: int,
    search: str | None,
    ordering: str,
    category_uid: str | None = None,
    uids: list[str] | None = None,
):
    items, total = list_assets(
        limit=limit,
        offset=offset,
        search=search,
        ordering=ordering,
        category_uid=category_uid,
        uids=uids,
    )
    return collection_response(items=items, total=total, limit=limit, offset=offset)


def get_asset_resource(asset_uid: str):
    return get_asset(asset_uid)


def _emit_progress(
    progress: ProgressCallback | None,
    step_key: str,
    status: str,
    message: str | None = None,
) -> None:
    if progress is not None:
        progress(step_key, status, message)


def _prepare_asset_registration(
    request: AssetRegistrationRequest,
    *,
    progress: ProgressCallback | None,
) -> tuple[Any, Any]:
    _emit_progress(progress, "prepare_scope", "running", "Preparing registration inputs.")
    symbols = request.symbols
    _emit_progress(
        progress,
        "prepare_scope",
        "succeeded",
        f"Prepared {len(symbols)} exact symbol(s).",
    )

    plan = build_binance_instrument_registration_plan(
        account_uid=request.account_uid,
        symbols=symbols,
        timeout=request.timeout,
        progress=progress,
    )

    _emit_progress(
        progress,
        "check_existing_assets",
        "running",
        "Checking canonical Binance asset IDs against registered Main Sequence assets.",
    )
    resolution = resolve_binance_instrument_registration_plan(plan, timeout=request.timeout)
    _emit_progress(
        progress,
        "check_existing_assets",
        "succeeded",
        (
            f"Found {len(resolution.existing_assets_by_symbol)} existing asset(s) and "
            f"{len(resolution.missing_assets)} asset(s) eligible for registration."
        ),
    )
    return plan, resolution


def build_asset_registration_discovery(
    request: AssetRegistrationRequest,
    *,
    progress: ProgressCallback | None = None,
) -> AssetRegistrationDiscoveryResponse:
    plan, resolution = _prepare_asset_registration(
        request,
        progress=progress,
    )
    _emit_progress(progress, "finalize_plan", "running", "Building the registration plan result.")
    result = AssetRegistrationDiscoveryResponse(
        request=request,
        plan_summary=plan.summary(),
        resolution_summary=resolution.summary(),
        can_register=not bool(plan.missing_symbols_from_binance),
        missing_symbols_from_binance=list(plan.missing_symbols_from_binance),
        missing_symbols_to_register=sorted(asset.symbol for asset in resolution.missing_assets),
        openfigi_unmatched_symbols=list(plan.openfigi_unmatched_symbols),
        warnings_by_symbol=dict(sorted(plan.warnings_by_symbol.items())),
    )
    _emit_progress(
        progress,
        "finalize_plan",
        "succeeded",
        "Registration plan is ready." if result.can_register else "Registration plan has blockers.",
    )
    return result


def execute_asset_registration(
    request: AssetRegistrationRequest,
    *,
    progress: ProgressCallback | None = None,
) -> AssetRegistrationExecuteResponse:
    plan, resolution = _prepare_asset_registration(
        request,
        progress=progress,
    )
    _emit_progress(
        progress,
        "register_assets",
        "running",
        f"Registering {len(resolution.missing_assets)} missing asset(s) and refreshing details.",
    )
    registration_result = register_binance_instrument_assets(
        registration_resolution=resolution,
        timeout=request.timeout,
    )
    _emit_progress(
        progress,
        "register_assets",
        "succeeded",
        f"Registered {len(registration_result['created_assets'])} new asset(s).",
    )
    _emit_progress(
        progress,
        "finalize_result",
        "running",
        "Building the registration execution result.",
    )
    result = AssetRegistrationExecuteResponse(
        request=request,
        plan_summary=plan.summary(),
        resolution_summary=resolution.summary(),
        assets_by_symbol=serialize_asset_mapping(registration_result["assets"]),
        registered_assets=registration_result["registered_assets"],
        existing_asset_uids_by_symbol=serialize_asset_mapping(
            registration_result["existing_assets"]
        ),
        created_asset_uids_by_symbol=serialize_asset_mapping(registration_result["created_assets"]),
        not_registered_missing_binance_symbols=list(
            registration_result["not_registered_missing_binance_symbols"]
        ),
        openfigi_unmatched_symbols=list(registration_result["openfigi_unmatched_symbols"]),
        warnings_by_symbol=dict(sorted(registration_result["warnings_by_symbol"].items())),
    )
    _emit_progress(
        progress,
        "finalize_result",
        "succeeded",
        "Registration execution is complete.",
    )
    return result


def _operation_response(operation: Any) -> AssetRegistrationOperationResponse:
    return AssetRegistrationOperationResponse(
        operation_uid=str(operation.uid),
        action=operation.action,
        status=operation.status,
        current_step=operation.current_step,
        steps=operation.steps,
        request=operation.request,
        result=operation.result,
        error=operation.error,
        created_at=operation.created_at,
        started_at=operation.started_at,
        updated_at=operation.updated_at,
        completed_at=operation.completed_at,
    )


def start_asset_registration_operation(
    *,
    action: str,
    request: AssetRegistrationRequest,
    owner_uid: str | None,
) -> AssetRegistrationOperationResponse:
    operation = create_asset_registration_operation(
        action=action,
        request=request.model_dump(mode="json"),
        owner_uid=owner_uid,
    )
    return _operation_response(operation)


def get_asset_registration_operation_status(
    operation_uid: str,
    *,
    owner_uid: str | None,
) -> AssetRegistrationOperationResponse:
    operation = get_asset_registration_operation(operation_uid)
    if operation is None or operation.owner_uid != owner_uid:
        raise LookupError(f"Asset registration operation {operation_uid} does not exist.")
    return _operation_response(operation)


def _exception_chain(exc: Exception) -> list[BaseException]:
    chain: list[BaseException] = []
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def _asset_registration_public_error(
    exc: Exception,
    *,
    step_key: str,
    timeout: float,
) -> dict[str, Any]:
    chain = _exception_chain(exc)
    exception_names = {type(item).__name__ for item in chain}
    message = str(exc)

    if step_key == "resolve_account":
        if isinstance(exc, LookupError) and "account registration" in message:
            return {
                "code": "account_registration_not_found",
                "message": (
                    "The selected Binance account registration does not exist. Select a registered "
                    "account or register one before retrying."
                ),
                "retryable": False,
            }
        if "Secret" in message or "EncryptionError" in exception_names:
            if "NameResolutionError" in exception_names or "gaierror" in exception_names:
                return {
                    "code": "credential_service_dns_failure",
                    "message": (
                        "DNS could not resolve the configured Main Sequence backend while "
                        "reading the key Secret that opens the selected account's stored "
                        "credentials."
                    ),
                    "retryable": True,
                }
            if isinstance(exc, LookupError):
                return {
                    "code": "account_credentials_missing",
                    "message": (
                        "The selected Binance account has no stored keys yet. Enter keys through the "
                        "managed credential form before retrying."
                    ),
                    "retryable": False,
                }
            return {
                "code": "credential_lookup_failed",
                "message": (
                    "The selected Binance account's stored credentials could not be opened: the "
                    "key Secret could not be read by this runtime. Check "
                    "backend connectivity and the Secret grant."
                ),
                "retryable": True,
            }
        return {
            "code": "account_resolution_failed",
            "message": (
                "The selected Binance account could not be resolved for asset registration. "
            ),
            "retryable": True,
        }

    if step_key == "load_binance_assets":
        if isinstance(exc, BinanceAPIError):
            status_code = getattr(exc, "status_code", None)
            if status_code in {401, 403}:
                detail = "Binance rejected the configured credentials."
            elif status_code == 429:
                detail = "Binance rate-limited the asset-catalog request."
            else:
                suffix = f" (HTTP {status_code})" if status_code else ""
                detail = f"Binance rejected the asset-catalog request{suffix}."
            return {"code": "binance_catalog_failed", "message": detail, "retryable": True}
        return {
            "code": "binance_catalog_unavailable",
            "message": (
                "The Binance asset catalog could not be loaded, so "
                "Check Binance connectivity and credentials."
            ),
            "retryable": True,
        }

    if step_key == "check_existing_assets":
        return {
            "code": "mainsequence_asset_lookup_failed",
            "message": "Main Sequence could not check the resolved Binance asset IDs.",
            "retryable": True,
        }
    if step_key == "register_assets":
        return {
            "code": "mainsequence_asset_registration_failed",
            "message": "Main Sequence could not register the Binance-backed assets.",
            "retryable": True,
        }

    public_error = api_http_error(exc).detail
    return (
        dict(public_error)
        if isinstance(public_error, dict)
        else {
            "code": "registration_failed",
            "message": str(public_error),
            "retryable": False,
        }
    )


def run_asset_registration_operation(
    operation_uid: str,
    *,
    action: str,
    request: AssetRegistrationRequest,
) -> None:
    """Run the operation in the background and record its progress.

    The operation is read once; each progress write starts from the row the previous one
    answered, never from a new read (issue #46).
    """
    operation = get_asset_registration_operation(operation_uid)
    if operation is None:
        raise LookupError(f"Asset registration operation {operation_uid!s} does not exist.")
    current_step = "prepare_scope"

    def progress(step_key: str, status: str, message: str | None) -> None:
        nonlocal current_step, operation
        current_step = step_key
        operation = set_asset_registration_step(
            operation,
            step_key=step_key,
            status=status,
            message=message,
        )

    try:
        if action == "plan":
            result = build_asset_registration_discovery(request, progress=progress)
        else:
            result = execute_asset_registration(request, progress=progress)
    except Exception as exc:
        public_error = _asset_registration_public_error(
            exc,
            step_key=current_step,
            timeout=request.timeout,
        )
        fail_asset_registration_operation(
            operation,
            step_key=current_step,
            error=public_error,
        )
        return

    complete_asset_registration_operation(
        operation,
        result=result.model_dump(mode="json"),
    )
