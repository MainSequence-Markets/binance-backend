from __future__ import annotations

from typing import Any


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
    """Registered Markets Assets by identifier: one Markets API row call."""

    if not unique_identifiers:
        return {}

    from ..assets.msm_runtime import create_spot_markets_runtime
    from ..markets_api import assets_by_unique_identifier

    create_spot_markets_runtime(timeout=timeout)
    return assets_by_unique_identifier(unique_identifiers)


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
    "apply_pricing_configurations",
    "compare_asset_against_payload",
    "query_existing_assets_by_unique_identifier",
]
