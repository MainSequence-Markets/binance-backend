from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Callable

from .utils import (
    apply_pricing_configurations,
    resolve_asset_payloads_for_registration,
)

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


def _load_mainsequence_client() -> Any:
    import mainsequence.client as msc

    return msc


def _emit_json(emit: EmitFn, payload: dict[str, Any]) -> None:
    emit(json.dumps(payload, indent=2, sort_keys=True))


def _payloads_for_plan(plan: Any, group_names: tuple[str, ...]) -> dict[str, list[dict[str, Any]]]:
    payloads_by_group: dict[str, list[dict[str, Any]]] = {}
    for group_name in group_names:
        assets = getattr(plan, group_name)
        payloads_by_group[group_name] = [asset.to_mainsequence_payload() for asset in assets]
    return payloads_by_group


def _group_assets_by_unique_identifier(plan: Any, group_names: tuple[str, ...]) -> dict[str, set[str]]:
    assets_by_group: dict[str, set[str]] = {}
    for group_name in group_names:
        assets = getattr(plan, group_name)
        assets_by_group[group_name] = {asset.unique_identifier for asset in assets}
    return assets_by_group


def _summary_counts(
    uids_by_group: dict[str, set[str]],
    payloads_by_uid: dict[str, dict[str, Any]],
) -> dict[str, int]:
    return {
        group_name: sum(1 for uid in unique_identifiers if uid in payloads_by_uid)
        for group_name, unique_identifiers in uids_by_group.items()
    }


def _create_missing_assets(
    payloads_by_uid: dict[str, dict[str, Any]],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    if not payloads_by_uid:
        return {}

    msc = _load_mainsequence_client()
    assets = msc.Asset.batch_get_or_register_custom_assets(
        list(payloads_by_uid.values()),
        timeout=timeout,
    )
    return {asset.unique_identifier: asset for asset in assets}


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

    spec = _build_registration_spec(request.asset_class)
    plan = spec.build_plan(request.symbol)
    payloads_by_group = _payloads_for_plan(plan, spec.group_names)
    payloads = [payload for group_payloads in payloads_by_group.values() for payload in group_payloads]
    resolution = resolve_asset_payloads_for_registration(payloads, timeout=timeout)

    if resolution.has_conflicts:
        raise RuntimeError(
            "Conflicting existing assets were found for the planned registration payloads:\n"
            + json.dumps(
                resolution.conflicting_assets_by_unique_identifier,
                indent=2,
                sort_keys=True,
            )
        )

    uids_by_group = _group_assets_by_unique_identifier(plan, spec.group_names)

    emit(f"Planned {spec.title}")
    _emit_json(
        emit,
        {
            "asset_class": request.asset_class,
            "symbol": request.symbol,
            "plan_summary": plan.summary(),
            "existing_counts": _summary_counts(
                uids_by_group,
                resolution.exact_existing_assets_by_unique_identifier,
            ),
            "to_create_counts": _summary_counts(
                uids_by_group,
                resolution.missing_payloads_by_unique_identifier,
            ),
            "existing_unique_identifiers": sorted(
                resolution.exact_existing_assets_by_unique_identifier.keys()
            ),
            "to_create_unique_identifiers": sorted(
                resolution.missing_payloads_by_unique_identifier.keys()
            ),
        },
    )

    emit("Executing registration against MainSequence...")
    created_assets_by_uid = _create_missing_assets(
        resolution.missing_payloads_by_unique_identifier,
        timeout=timeout,
    )
    resolved_assets_by_uid = {
        **resolution.exact_existing_assets_by_unique_identifier,
        **created_assets_by_uid,
    }

    if request.attach_pricing_details:
        apply_pricing_configurations(
            assets_by_unique_identifier=resolved_assets_by_uid,
            pricing_configurations_by_unique_identifier=plan.pricing_configurations(),
            timeout=timeout,
        )

    _emit_json(
        emit,
        {
            "asset_class": request.asset_class,
            "symbol": request.symbol,
            "resolved_assets": {
                unique_identifier: asset.id
                for unique_identifier, asset in resolved_assets_by_uid.items()
            },
            "existing_assets": {
                unique_identifier: asset.id
                for unique_identifier, asset in resolution.exact_existing_assets_by_unique_identifier.items()
            },
            "created_assets": {
                unique_identifier: asset.id
                for unique_identifier, asset in created_assets_by_uid.items()
            },
        },
    )


__all__ = [
    "COINM_FUTURE_ASSET_CLASS",
    "OPTION_ASSET_CLASS",
    "SPOT_ASSET_CLASS",
    "SingleAssetRegistrationRequest",
    "USDM_DELIVERY_FUTURE_ASSET_CLASS",
    "USDM_FUTURE_ASSET_CLASS",
    "run_single_asset_registration",
]
