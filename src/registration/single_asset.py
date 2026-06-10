from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Callable

SPOT_ASSET_CLASS = "spot"
OPTION_ASSET_CLASS = "option"
USDM_FUTURE_ASSET_CLASS = "usdm-future"
USDM_DELIVERY_FUTURE_ASSET_CLASS = "usdm-delivery-future"
COINM_FUTURE_ASSET_CLASS = "coinm-future"

EmitFn = Callable[[str], None]


@dataclass(frozen=True)
class SingleAssetRegistrationRequest:
    asset_class: str
    symbol: str
    attach_pricing_details: bool = False


@dataclass(frozen=True)
class SingleAssetRegistrationSpec:
    build_plan: Callable[[str], Any]
    group_names: tuple[str, ...]
    title: str


def _build_registration_spec(asset_class: str) -> SingleAssetRegistrationSpec:
    if asset_class == SPOT_ASSET_CLASS:
        from ..assets import build_single_spot_pair_registration_plan

        return SingleAssetRegistrationSpec(
            build_plan=build_single_spot_pair_registration_plan,
            group_names=("currencies", "spot_pairs"),
            title="Binance SPOT asset registration",
        )

    if asset_class == OPTION_ASSET_CLASS:
        from ..assets import build_single_option_registration_plan

        return SingleAssetRegistrationSpec(
            build_plan=build_single_option_registration_plan,
            group_names=("currencies", "options"),
            title="Binance options asset registration",
        )

    if asset_class == USDM_FUTURE_ASSET_CLASS:
        from ..assets import build_single_usdm_perpetual_registration_plan

        return SingleAssetRegistrationSpec(
            build_plan=build_single_usdm_perpetual_registration_plan,
            group_names=("currencies", "perpetuals"),
            title="Binance USDM futures asset registration",
        )

    if asset_class == USDM_DELIVERY_FUTURE_ASSET_CLASS:
        from ..assets import build_single_usdm_delivery_registration_plan

        return SingleAssetRegistrationSpec(
            build_plan=build_single_usdm_delivery_registration_plan,
            group_names=("currencies", "delivery_futures"),
            title="Binance USDM delivery futures asset registration",
        )

    if asset_class == COINM_FUTURE_ASSET_CLASS:
        from ..assets import build_single_coinm_registration_plan

        return SingleAssetRegistrationSpec(
            build_plan=build_single_coinm_registration_plan,
            group_names=("currencies", "perpetuals", "delivery_futures"),
            title="Binance COIN-M futures asset registration",
        )

    raise ValueError(f"Unsupported asset class: {asset_class!r}")


def _emit_json(emit: EmitFn, payload: dict[str, Any]) -> None:
    emit(json.dumps(payload, indent=2, sort_keys=True))


def _serialize_asset_uids(assets_by_unique_identifier: dict[str, Any]) -> dict[str, str]:
    return {
        unique_identifier: str(asset.uid)
        for unique_identifier, asset in assets_by_unique_identifier.items()
    }


def _run_spot_single_asset_registration(
    request: SingleAssetRegistrationRequest,
    *,
    emit: EmitFn = print,
    timeout: float | None = None,
) -> None:
    from ..assets import (
        build_single_spot_pair_registration_plan,
        register_binance_spot_assets,
        resolve_binance_spot_registration_plan,
    )

    plan = build_single_spot_pair_registration_plan(request.symbol)
    resolution = resolve_binance_spot_registration_plan(plan, timeout=timeout)

    if resolution.has_conflicts:
        raise RuntimeError(
            "Conflicting existing ms-markets spot assets were found for the planned registration:\n"
            + json.dumps(
                resolution.conflicting_assets_by_unique_identifier,
                indent=2,
                sort_keys=True,
            )
        )

    emit("Planned Binance SPOT asset registration")
    _emit_json(
        emit,
        {
            "asset_class": request.asset_class,
            "symbol": request.symbol,
            "plan_summary": plan.summary(),
            "existing_counts": {
                "currencies": len(resolution.existing_currency_uids_by_unique_identifier),
                "spot_pairs": len(resolution.existing_spot_pair_uids_by_unique_identifier),
            },
            "to_create_counts": {
                "currencies": len(resolution.missing_currencies),
                "spot_pairs": len(resolution.missing_spot_pairs),
            },
            "existing_unique_identifiers": sorted(
                [
                    *resolution.existing_currency_uids_by_unique_identifier.keys(),
                    *resolution.existing_spot_pair_uids_by_unique_identifier.keys(),
                ]
            ),
            "to_create_unique_identifiers": sorted(
                [
                    *(asset.unique_identifier for asset in resolution.missing_currencies),
                    *(asset.unique_identifier for asset in resolution.missing_spot_pairs),
                ]
            ),
        },
    )

    emit("Executing registration against MainSequence...")
    results = register_binance_spot_assets(
        plan=plan,
        attach_pricing_details=request.attach_pricing_details,
        registration_resolution=resolution,
        timeout=timeout,
    )
    _emit_json(
        emit,
        {
            "asset_class": request.asset_class,
            "symbol": request.symbol,
            "resolved_currencies": _serialize_asset_uids(results["currencies"]),
            "resolved_spot_pairs": _serialize_asset_uids(results["spot_pairs"]),
            "existing_currencies": _serialize_asset_uids(results["existing_currencies"]),
            "existing_spot_pairs": _serialize_asset_uids(results["existing_spot_pairs"]),
            "created_currencies": _serialize_asset_uids(results["created_currencies"]),
            "created_spot_pairs": _serialize_asset_uids(results["created_spot_pairs"]),
        },
    )


def _run_futures_single_asset_registration(
    request: SingleAssetRegistrationRequest,
    *,
    emit: EmitFn = print,
    timeout: float | None = None,
) -> None:
    from ..assets import (
        register_binance_futures_assets,
        resolve_binance_futures_registration_plan,
    )

    spec = _build_registration_spec(request.asset_class)
    plan = spec.build_plan(request.symbol)
    resolution = resolve_binance_futures_registration_plan(plan, timeout=timeout)

    if resolution.has_conflicts:
        raise RuntimeError(
            "Conflicting existing ms-markets futures assets were found for the planned registration:\n"
            + json.dumps(
                resolution.conflicting_assets_by_unique_identifier,
                indent=2,
                sort_keys=True,
            )
        )

    emit(f"Planned {spec.title}")
    _emit_json(
        emit,
        {
            "asset_class": request.asset_class,
            "symbol": request.symbol,
            "plan_summary": plan.summary(),
            "existing_counts": {
                "currency_references": len(
                    resolution.existing_currency_uids_by_unique_identifier
                ),
                "underlying_indexes": len(
                    resolution.existing_index_uids_by_unique_identifier
                ),
                "futures": len(resolution.existing_future_uids_by_unique_identifier),
            },
            "to_create_counts": {
                "currency_references": len(
                    resolution.missing_currency_unique_identifiers
                ),
                "underlying_indexes": len(resolution.missing_indexes),
                "futures": len(resolution.missing_futures),
            },
            "existing_unique_identifiers": sorted(
                [
                    *resolution.existing_currency_uids_by_unique_identifier.keys(),
                    *resolution.existing_index_uids_by_unique_identifier.keys(),
                    *resolution.existing_future_uids_by_unique_identifier.keys(),
                ]
            ),
            "to_create_unique_identifiers": sorted(
                [
                    *resolution.missing_currency_unique_identifiers,
                    *(index.unique_identifier for index in resolution.missing_indexes),
                    *(future.unique_identifier for future in resolution.missing_futures),
                ]
            ),
        },
    )

    emit("Executing registration against MainSequence...")
    results = register_binance_futures_assets(
        plan,
        attach_pricing_details=request.attach_pricing_details,
        registration_resolution=resolution,
        timeout=timeout,
    )
    _emit_json(
        emit,
        {
            "asset_class": request.asset_class,
            "symbol": request.symbol,
            "resolved_currency_references": _serialize_asset_uids(
                results["currency_references"]
            ),
            "resolved_underlying_indexes": {
                unique_identifier: str(index.uid)
                for unique_identifier, index in results["underlying_indexes"].items()
            },
            "resolved_futures": _serialize_asset_uids(results["futures"]),
            "existing_currency_references": _serialize_asset_uids(
                results["existing_currency_references"]
            ),
            "existing_underlying_indexes": {
                unique_identifier: str(index.uid)
                for unique_identifier, index in results["existing_underlying_indexes"].items()
            },
            "existing_futures": _serialize_asset_uids(results["existing_futures"]),
            "created_currency_references": _serialize_asset_uids(
                results["created_currency_references"]
            ),
            "created_underlying_indexes": {
                unique_identifier: str(index.uid)
                for unique_identifier, index in results["created_underlying_indexes"].items()
            },
            "created_futures": _serialize_asset_uids(results["created_futures"]),
        },
    )


def _run_options_single_asset_registration(
    request: SingleAssetRegistrationRequest,
    *,
    emit: EmitFn = print,
    timeout: float | None = None,
) -> None:
    from ..assets import (
        build_single_option_registration_plan,
        register_binance_options_assets,
    )

    plan = build_single_option_registration_plan(request.symbol)

    emit("Planned Binance options asset registration")
    _emit_json(
        emit,
        {
            "asset_class": request.asset_class,
            "symbol": request.symbol,
            "plan_summary": plan.summary(),
            "planned_unique_identifiers": sorted(
                [
                    *(currency.unique_identifier for currency in plan.currencies),
                    *(option.unique_identifier for option in plan.options),
                ]
            ),
        },
    )

    emit("Executing registration against MainSequence...")
    results = register_binance_options_assets(
        plan=plan,
        attach_pricing_details=request.attach_pricing_details,
        timeout=timeout,
    )
    _emit_json(
        emit,
        {
            "asset_class": request.asset_class,
            "symbol": request.symbol,
            "resolved_currencies": _serialize_asset_uids(results["currencies"]),
            "resolved_options": _serialize_asset_uids(results["options"]),
            "existing_currencies": _serialize_asset_uids(
                results["existing_currencies"]
            ),
            "existing_options": _serialize_asset_uids(results["existing_options"]),
            "created_currencies": _serialize_asset_uids(results["created_currencies"]),
            "created_options": _serialize_asset_uids(results["created_options"]),
        },
    )


def run_single_asset_registration(
    request: SingleAssetRegistrationRequest,
    *,
    emit: EmitFn = print,
    timeout: float | None = None,
) -> None:
    if request.asset_class == SPOT_ASSET_CLASS:
        _run_spot_single_asset_registration(
            request,
            emit=emit,
            timeout=timeout,
        )
        return

    if request.asset_class == OPTION_ASSET_CLASS:
        _run_options_single_asset_registration(
            request,
            emit=emit,
            timeout=timeout,
        )
        return

    if request.asset_class in {
        USDM_FUTURE_ASSET_CLASS,
        USDM_DELIVERY_FUTURE_ASSET_CLASS,
        COINM_FUTURE_ASSET_CLASS,
    }:
        _run_futures_single_asset_registration(
            request,
            emit=emit,
            timeout=timeout,
        )
        return

    raise ValueError(f"Unsupported asset class: {request.asset_class!r}")


__all__ = [
    "COINM_FUTURE_ASSET_CLASS",
    "OPTION_ASSET_CLASS",
    "SPOT_ASSET_CLASS",
    "SingleAssetRegistrationRequest",
    "USDM_DELIVERY_FUTURE_ASSET_CLASS",
    "USDM_FUTURE_ASSET_CLASS",
    "run_single_asset_registration",
]
