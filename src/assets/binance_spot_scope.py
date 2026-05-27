from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from msm.api.assets import CURRENCY_SPOT_ASSET_TYPE

from .msm_runtime import create_spot_markets_runtime

BINANCE_SPOT_UNIQUE_IDENTIFIER_SUFFIX = "__BINANCE"
DEFAULT_SPOT_SCOPE_LOOKUP_LIMIT = 10_000


def normalize_spot_ticker_unique_identifier(ticker: str) -> str:
    normalized = ticker.strip().upper()
    if not normalized:
        raise ValueError("Spot ticker must not be empty.")

    if normalized.endswith(BINANCE_SPOT_UNIQUE_IDENTIFIER_SUFFIX):
        unique_identifier = normalized
    else:
        parts = [part.strip() for part in normalized.split("/", maxsplit=1)]
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(
                "Spot ticker scope must use '<BASE>/<QUOTE>' or "
                "'<BASE>/<QUOTE>__BINANCE' format."
            )
        unique_identifier = (
            f"{parts[0]}/{parts[1]}{BINANCE_SPOT_UNIQUE_IDENTIFIER_SUFFIX}"
        )

    validate_spot_pair_unique_identifier(unique_identifier)
    return unique_identifier


def validate_spot_pair_unique_identifier(unique_identifier: str) -> None:
    if not unique_identifier.endswith(BINANCE_SPOT_UNIQUE_IDENTIFIER_SUFFIX):
        raise ValueError(
            "Binance spot pair unique_identifier must end with "
            f"{BINANCE_SPOT_UNIQUE_IDENTIFIER_SUFFIX!r}: {unique_identifier!r}."
        )
    pair = unique_identifier.removesuffix(BINANCE_SPOT_UNIQUE_IDENTIFIER_SUFFIX)
    base_quote = pair.split("/", maxsplit=1)
    if len(base_quote) != 2 or not base_quote[0] or not base_quote[1]:
        raise ValueError(
            "Binance spot pair unique_identifier must use '<BASE>/<QUOTE>__BINANCE' "
            f"format: {unique_identifier!r}."
        )


def binance_symbol_from_spot_unique_identifier(unique_identifier: str) -> str:
    validate_spot_pair_unique_identifier(unique_identifier)
    pair = unique_identifier.removesuffix(BINANCE_SPOT_UNIQUE_IDENTIFIER_SUFFIX)
    return pair.replace("/", "")


def looks_like_binance_spot_category_unique_identifier(unique_identifier: str) -> bool:
    normalized = unique_identifier.strip().upper()
    return normalized.startswith("BINANCE__") and "_SPOT" in normalized


def _load_msm_assets_api() -> tuple[Any, Any, Any]:
    from msm.api.assets import Asset, AssetCategory, AssetCategoryMembership

    return Asset, AssetCategory, AssetCategoryMembership


def _load_msm_query_helpers() -> tuple[Any, Any]:
    from msm.api.base import operation_result_rows
    from msm.repositories.crud import search_model

    return operation_result_rows, search_model


def _coerce_uuid(value: uuid.UUID | str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def _query_spot_assets_by_unique_identifier(
    unique_identifiers: Iterable[str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    query_identifiers = sorted(
        {str(unique_identifier) for unique_identifier in unique_identifiers}
    )
    if not query_identifiers:
        return {}

    create_spot_markets_runtime(include_categories=True, timeout=timeout)
    Asset, _, _ = _load_msm_assets_api()
    operation_result_rows, search_model = _load_msm_query_helpers()
    result = search_model(
        Asset._active_context(),
        model=Asset.__table__,
        filters={"asset_type": CURRENCY_SPOT_ASSET_TYPE},
        in_filters={"unique_identifier": query_identifiers},
        limit=max(500, len(query_identifiers)),
    )
    return {
        asset.unique_identifier: asset
        for asset in (
            Asset.model_validate(row) for row in operation_result_rows(result)
        )
    }


def _query_spot_assets_by_uid(
    asset_uids: Iterable[uuid.UUID | str],
    *,
    timeout: float | None = None,
) -> dict[uuid.UUID, Any]:
    normalized_uids = sorted(
        {_coerce_uuid(asset_uid) for asset_uid in asset_uids},
        key=str,
    )
    if not normalized_uids:
        return {}

    create_spot_markets_runtime(include_categories=True, timeout=timeout)
    Asset, _, _ = _load_msm_assets_api()
    operation_result_rows, search_model = _load_msm_query_helpers()
    result = search_model(
        Asset._active_context(),
        model=Asset.__table__,
        filters={"asset_type": CURRENCY_SPOT_ASSET_TYPE},
        in_filters={"uid": normalized_uids},
        limit=max(500, len(normalized_uids)),
    )
    return {
        _coerce_uuid(asset.uid): asset
        for asset in (
            Asset.model_validate(row) for row in operation_result_rows(result)
        )
    }


def resolve_spot_assets_for_tickers(
    tickers: Iterable[str],
    *,
    timeout: float | None = None,
) -> list[Any]:
    unique_identifiers = [
        normalize_spot_ticker_unique_identifier(ticker) for ticker in tickers
    ]
    assets_by_unique_identifier = _query_spot_assets_by_unique_identifier(
        unique_identifiers,
        timeout=timeout,
    )
    missing = [
        unique_identifier
        for unique_identifier in unique_identifiers
        if unique_identifier not in assets_by_unique_identifier
    ]
    if missing:
        raise ValueError(
            "No registered ms-markets Binance spot assets matched tickers: "
            f"{missing!r}."
        )
    return [
        assets_by_unique_identifier[unique_identifier]
        for unique_identifier in unique_identifiers
    ]


def resolve_spot_assets_from_category_unique_identifier(
    asset_category_unique_identifier: str,
    *,
    missing_ok: bool = False,
    timeout: float | None = None,
    membership_limit: int = DEFAULT_SPOT_SCOPE_LOOKUP_LIMIT,
) -> list[Any] | None:
    create_spot_markets_runtime(include_categories=True, timeout=timeout)
    _, AssetCategory, AssetCategoryMembership = _load_msm_assets_api()
    category = AssetCategory.get_by_unique_identifier(asset_category_unique_identifier)
    if category is None:
        if missing_ok:
            return None
        raise ValueError(
            "Missing ms-markets Binance spot asset category for DataNode config: "
            f"{asset_category_unique_identifier!r}"
        )

    memberships = AssetCategoryMembership.filter(
        category_uid=category.uid,
        limit=membership_limit,
    )
    asset_uids = [membership.asset_uid for membership in memberships]
    if not asset_uids:
        return []

    assets_by_uid = _query_spot_assets_by_uid(asset_uids, timeout=timeout)
    missing = [
        str(asset_uid)
        for asset_uid in asset_uids
        if _coerce_uuid(asset_uid) not in assets_by_uid
    ]
    if missing:
        raise ValueError(
            "Binance spot asset category contains asset UUIDs that could not be "
            f"loaded from ms-markets AssetTable: {missing!r}."
        )
    return [assets_by_uid[_coerce_uuid(asset_uid)] for asset_uid in asset_uids]


__all__ = [
    "binance_symbol_from_spot_unique_identifier",
    "looks_like_binance_spot_category_unique_identifier",
    "normalize_spot_ticker_unique_identifier",
    "resolve_spot_assets_for_tickers",
    "resolve_spot_assets_from_category_unique_identifier",
    "validate_spot_pair_unique_identifier",
]
