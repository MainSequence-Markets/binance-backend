from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def _load_mainsequence_client() -> Any:
    import mainsequence.client as msc

    return msc


def _asset_to_comparable_payload(asset: Any) -> dict[str, Any]:
    snapshot = getattr(asset, "current_snapshot", None)
    return {
        "unique_identifier": getattr(asset, "unique_identifier", None),
        "is_tradable": getattr(asset, "is_tradable", None),
        "security_type": getattr(asset, "security_type", None),
        "security_type_2": getattr(asset, "security_type_2", None),
        "security_market_sector": getattr(asset, "security_market_sector", None),
        "snapshot": {
            "name": getattr(snapshot, "name", None) if snapshot else None,
            "ticker": getattr(snapshot, "ticker", None) if snapshot else None,
            "exchange_code": getattr(snapshot, "exchange_code", None) if snapshot else None,
            "asset_ticker_group_id": (
                getattr(snapshot, "asset_ticker_group_id", None) if snapshot else None
            ),
            "venue_specific_properties": (
                getattr(snapshot, "venue_specific_properties", None) if snapshot else None
            ),
        },
    }


def _compare_planned_to_actual(
    planned: Any,
    actual: Any,
    *,
    path: str = "",
) -> list[str]:
    if isinstance(planned, dict):
        if not isinstance(actual, dict):
            return [f"{path or '<root>'}: expected dict, found {type(actual).__name__}"]
        mismatches: list[str] = []
        for key, planned_value in planned.items():
            key_path = f"{path}.{key}" if path else key
            if key not in actual:
                mismatches.append(f"{key_path}: missing")
                continue
            mismatches.extend(
                _compare_planned_to_actual(planned_value, actual[key], path=key_path)
            )
        return mismatches

    if isinstance(planned, list):
        if not isinstance(actual, list):
            return [f"{path or '<root>'}: expected list, found {type(actual).__name__}"]
        if planned != actual:
            return [f"{path or '<root>'}: expected {planned!r}, found {actual!r}"]
        return []

    if planned != actual:
        return [f"{path or '<root>'}: expected {planned!r}, found {actual!r}"]
    return []


def compare_asset_against_payload(asset: Any, payload: dict[str, Any]) -> list[str]:
    actual_payload = _asset_to_comparable_payload(asset)
    return _compare_planned_to_actual(payload, actual_payload)


def query_existing_assets_by_unique_identifier(
    unique_identifiers: list[str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    if not unique_identifiers:
        return {}

    msc = _load_mainsequence_client()
    query_identifiers = sorted(set(unique_identifiers))
    assets = msc.Asset.query(
        unique_identifier__in=query_identifiers,
        per_page=min(500, len(query_identifiers)),
        timeout=timeout,
    )
    return {asset.unique_identifier: asset for asset in assets}


def find_equivalent_assets_by_characteristics(
    payload: dict[str, Any],
    *,
    timeout: float | None = None,
) -> list[Any]:
    snapshot = payload["snapshot"]
    msc = _load_mainsequence_client()
    candidates = msc.Asset.filter(
        ticker=snapshot["ticker"],
        exchange_code=snapshot["exchange_code"],
        asset_ticker_group_id=snapshot["asset_ticker_group_id"],
        security_type=payload["security_type"],
        security_type_2=payload["security_type_2"],
        security_market_sector=payload["security_market_sector"],
        timeout=timeout,
    )
    return [
        asset
        for asset in candidates
        if not compare_asset_against_payload(asset, payload)
    ]


@dataclass(frozen=True)
class AssetRegistrationResolution:
    exact_existing_assets_by_unique_identifier: dict[str, Any]
    missing_payloads_by_unique_identifier: dict[str, dict[str, Any]]
    conflicting_assets_by_unique_identifier: dict[str, dict[str, Any]]

    @property
    def has_conflicts(self) -> bool:
        return bool(self.conflicting_assets_by_unique_identifier)


def resolve_asset_payloads_for_registration(
    payloads: list[dict[str, Any]],
    *,
    timeout: float | None = None,
) -> AssetRegistrationResolution:
    existing_by_uid = query_existing_assets_by_unique_identifier(
        [payload["unique_identifier"] for payload in payloads],
        timeout=timeout,
    )

    exact_existing_assets_by_uid: dict[str, Any] = {}
    missing_payloads_by_uid: dict[str, dict[str, Any]] = {}
    conflicting_assets_by_uid: dict[str, dict[str, Any]] = {}

    for payload in payloads:
        unique_identifier = payload["unique_identifier"]
        existing_asset = existing_by_uid.get(unique_identifier)
        if existing_asset is not None:
            mismatches = compare_asset_against_payload(existing_asset, payload)
            if mismatches:
                conflicting_assets_by_uid[unique_identifier] = {
                    "reason": "existing_asset_mismatch",
                    "mismatches": mismatches,
                    "existing_asset_id": getattr(existing_asset, "id", None),
                }
                continue
            exact_existing_assets_by_uid[unique_identifier] = existing_asset
            continue

        equivalent_assets = find_equivalent_assets_by_characteristics(
            payload,
            timeout=timeout,
        )
        if equivalent_assets:
            conflicting_assets_by_uid[unique_identifier] = {
                "reason": "equivalent_asset_exists_with_different_unique_identifier",
                "existing_unique_identifiers": [
                    asset.unique_identifier for asset in equivalent_assets
                ],
                "existing_asset_ids": [asset.id for asset in equivalent_assets],
            }
            continue

        missing_payloads_by_uid[unique_identifier] = payload

    return AssetRegistrationResolution(
        exact_existing_assets_by_unique_identifier=exact_existing_assets_by_uid,
        missing_payloads_by_unique_identifier=missing_payloads_by_uid,
        conflicting_assets_by_unique_identifier=conflicting_assets_by_uid,
    )


def apply_pricing_configurations(
    *,
    assets_by_unique_identifier: dict[str, Any],
    pricing_configurations_by_unique_identifier: dict[str, Any],
    pricing_details_date: Any = None,
    timeout: float | None = None,
) -> None:
    for unique_identifier, asset in assets_by_unique_identifier.items():
        pricing_configuration = pricing_configurations_by_unique_identifier[unique_identifier]
        asset.add_instrument_pricing_details(
            pricing_configuration.to_backend_payload(
                asset_id=asset.id,
                pricing_details_date=pricing_details_date,
            ),
            timeout=timeout,
        )


__all__ = [
    "AssetRegistrationResolution",
    "apply_pricing_configurations",
    "compare_asset_against_payload",
    "find_equivalent_assets_by_characteristics",
    "query_existing_assets_by_unique_identifier",
    "resolve_asset_payloads_for_registration",
]
