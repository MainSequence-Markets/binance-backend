from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class MsmAssetTypeDefinition:
    asset_type: str
    display_name: str
    description: str


@dataclass(frozen=True)
class MsmAssetRegistrationDefinition:
    unique_identifier: str
    asset_type: str
    snapshot: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MsmAssetRegistrationResult:
    assets_by_unique_identifier: dict[str, Any]
    existing_assets_by_unique_identifier: dict[str, Any]
    created_assets_by_unique_identifier: dict[str, Any]


@dataclass(frozen=True)
class MsmCurrencySpotRegistrationDefinition:
    unique_identifier: str
    base_currency_unique_identifier: str
    quote_currency_unique_identifier: str
    snapshot: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MsmFutureRegistrationDefinition:
    unique_identifier: str
    payload: dict[str, Any]
    snapshot: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MsmIndexRegistrationDefinition:
    unique_identifier: str
    display_name: str
    provider: str
    metadata_json: dict[str, Any]


@dataclass(frozen=True)
class MsmIndexRegistrationResult:
    indexes_by_unique_identifier: dict[str, Any]
    existing_indexes_by_unique_identifier: dict[str, Any]
    created_indexes_by_unique_identifier: dict[str, Any]


def _load_msm_assets_api() -> tuple[Any, Any]:
    from msm.api.assets import Asset, AssetType

    return Asset, AssetType


def _load_msm_currency_spot_api() -> Any:
    from msm.api.assets import CurrencySpot

    return CurrencySpot


def _load_msm_future_api() -> Any:
    from msm.api.derivatives import Future

    return Future


def _load_msm_index_api() -> Any:
    from msm.api.indices import Index

    return Index


def _load_msm_index_type_api() -> Any:
    from msm.api.indices import IndexType

    return IndexType


def query_msm_assets_by_unique_identifier(
    unique_identifiers: list[str],
) -> dict[str, Any]:
    if not unique_identifiers:
        return {}

    from msm.api.base import operation_result_rows
    from msm.repositories.crud import search_model

    Asset, _ = _load_msm_assets_api()
    identifiers = sorted(set(str(value) for value in unique_identifiers if str(value)))
    if not identifiers:
        return {}

    result = search_model(
        Asset._active_context(),
        model=Asset.__table__,
        in_filters={"unique_identifier": identifiers},
        limit=max(500, len(identifiers)),
    )
    return {
        asset.unique_identifier: asset
        for asset in (
            Asset.model_validate(row) for row in operation_result_rows(result)
        )
    }


def ensure_msm_asset_types(asset_types: list[MsmAssetTypeDefinition]) -> None:
    if not asset_types:
        return

    _, AssetType = _load_msm_assets_api()
    deduped_asset_types: dict[str, MsmAssetTypeDefinition] = {}
    for asset_type in asset_types:
        existing = deduped_asset_types.get(asset_type.asset_type)
        if existing is not None and existing != asset_type:
            raise RuntimeError(
                "Conflicting ms-markets asset type definitions were provided for "
                f"{asset_type.asset_type!r}: {existing!r} != {asset_type!r}"
            )
        deduped_asset_types[asset_type.asset_type] = asset_type

    for asset_type in deduped_asset_types.values():
        AssetType.upsert(
            asset_type=asset_type.asset_type,
            display_name=asset_type.display_name,
            description=asset_type.description,
        )


def _snapshot_rows(
    definitions: list[MsmAssetRegistrationDefinition],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for definition in definitions:
        row = {
            "asset_identifier": definition.unique_identifier,
            **definition.snapshot,
        }
        rows.append(row)
    return rows


def publish_msm_asset_registration_snapshots(
    definitions: list[MsmAssetRegistrationDefinition],
    *,
    time_index: dt.datetime | None = None,
) -> None:
    if not definitions:
        return

    from .asset_snapshots import publish_asset_current_snapshots

    publish_asset_current_snapshots(
        _snapshot_rows(definitions),
        time_index=time_index,
    )


def ensure_msm_assets(
    definitions: list[MsmAssetRegistrationDefinition],
    *,
    asset_types: list[MsmAssetTypeDefinition],
    existing_assets_by_unique_identifier: dict[str, Any] | None = None,
    time_index: dt.datetime | None = None,
    publish_snapshots: bool = True,
) -> MsmAssetRegistrationResult:
    """One canonical path for generic ms-markets AssetTable registration."""

    if not definitions:
        return MsmAssetRegistrationResult(
            assets_by_unique_identifier={},
            existing_assets_by_unique_identifier={},
            created_assets_by_unique_identifier={},
        )

    deduped_definitions_by_uid: dict[str, MsmAssetRegistrationDefinition] = {}
    for definition in definitions:
        existing = deduped_definitions_by_uid.get(definition.unique_identifier)
        if existing is not None and existing != definition:
            raise RuntimeError(
                "Conflicting ms-markets asset registration definitions were provided for "
                f"{definition.unique_identifier!r}: {existing!r} != {definition!r}"
            )
        deduped_definitions_by_uid[definition.unique_identifier] = definition
    deduped_definitions = list(deduped_definitions_by_uid.values())
    expected_types = {
        definition.unique_identifier: definition.asset_type
        for definition in deduped_definitions
    }

    ensure_msm_asset_types(asset_types)
    existing_assets = dict(existing_assets_by_unique_identifier or {})
    missing_from_existing = [
        unique_identifier
        for unique_identifier in expected_types
        if unique_identifier not in existing_assets
    ]
    existing_assets.update(query_msm_assets_by_unique_identifier(missing_from_existing))

    conflicts = {
        unique_identifier: {
            "expected_asset_type": expected_type,
            "existing_asset_type": getattr(asset, "asset_type", None),
            "existing_asset_uid": str(getattr(asset, "uid", "")),
        }
        for unique_identifier, expected_type in expected_types.items()
        if (asset := existing_assets.get(unique_identifier)) is not None
        and getattr(asset, "asset_type", None) != expected_type
    }
    if conflicts:
        raise RuntimeError(
            "Conflicting existing ms-markets assets were found for the planned registration: "
            f"{conflicts!r}"
        )

    Asset, _ = _load_msm_assets_api()
    created_assets: dict[str, Any] = {}
    for definition in deduped_definitions:
        if definition.unique_identifier in existing_assets:
            continue
        asset = Asset.upsert(
            unique_identifier=definition.unique_identifier,
            asset_type=definition.asset_type,
        )
        created_assets[asset.unique_identifier] = asset

    assets = {
        unique_identifier: asset
        for unique_identifier in expected_types
        if (asset := existing_assets.get(unique_identifier) or created_assets.get(unique_identifier))
        is not None
    }
    if publish_snapshots:
        publish_msm_asset_registration_snapshots(
            deduped_definitions,
            time_index=time_index,
        )

    return MsmAssetRegistrationResult(
        assets_by_unique_identifier=assets,
        existing_assets_by_unique_identifier={
            unique_identifier: existing_assets[unique_identifier]
            for unique_identifier in expected_types
            if unique_identifier in existing_assets
        },
        created_assets_by_unique_identifier=created_assets,
    )


def _dedupe_currency_spot_definitions(
    definitions: list[MsmCurrencySpotRegistrationDefinition],
) -> list[MsmCurrencySpotRegistrationDefinition]:
    deduped: dict[str, MsmCurrencySpotRegistrationDefinition] = {}
    for definition in definitions:
        existing = deduped.get(definition.unique_identifier)
        if existing is not None and existing != definition:
            raise RuntimeError(
                "Conflicting ms-markets CurrencySpot registration definitions were "
                f"provided for {definition.unique_identifier!r}: "
                f"{existing!r} != {definition!r}"
            )
        deduped[definition.unique_identifier] = definition
    return list(deduped.values())


def ensure_msm_currency_spot_assets(
    definitions: list[MsmCurrencySpotRegistrationDefinition],
    *,
    currency_assets_by_unique_identifier: dict[str, Any],
    existing_assets_by_unique_identifier: dict[str, Any] | None = None,
    time_index: dt.datetime | None = None,
    publish_snapshots: bool = True,
) -> MsmAssetRegistrationResult:
    """Register spot-pair assets through the typed ms-markets CurrencySpot API."""

    if not definitions:
        return MsmAssetRegistrationResult(
            assets_by_unique_identifier={},
            existing_assets_by_unique_identifier={},
            created_assets_by_unique_identifier={},
        )

    deduped_definitions = _dedupe_currency_spot_definitions(definitions)
    existing_assets = dict(existing_assets_by_unique_identifier or {})
    CurrencySpot = _load_msm_currency_spot_api()
    created_assets: dict[str, Any] = {}
    for definition in deduped_definitions:
        if definition.unique_identifier in existing_assets:
            continue
        try:
            base_currency = currency_assets_by_unique_identifier[
                definition.base_currency_unique_identifier
            ]
            quote_currency = currency_assets_by_unique_identifier[
                definition.quote_currency_unique_identifier
            ]
        except KeyError as exc:
            raise RuntimeError(
                "Cannot register CurrencySpot asset "
                f"{definition.unique_identifier!r}; missing referenced currency "
                f"{exc.args[0]!r}."
            ) from exc
        asset = CurrencySpot.upsert(
            unique_identifier=definition.unique_identifier,
            base_currency_uid=base_currency.uid,
            quote_currency_uid=quote_currency.uid,
        )
        created_assets[asset.unique_identifier] = asset

    assets = {
        definition.unique_identifier: asset
        for definition in deduped_definitions
        if (
            asset := existing_assets.get(definition.unique_identifier)
            or created_assets.get(definition.unique_identifier)
        )
        is not None
    }
    if publish_snapshots:
        publish_msm_asset_registration_snapshots(
            [
                MsmAssetRegistrationDefinition(
                    unique_identifier=definition.unique_identifier,
                    asset_type="currency_spot",
                    snapshot=definition.snapshot,
                )
                for definition in deduped_definitions
            ],
            time_index=time_index,
        )

    return MsmAssetRegistrationResult(
        assets_by_unique_identifier=assets,
        existing_assets_by_unique_identifier={
            definition.unique_identifier: existing_assets[definition.unique_identifier]
            for definition in deduped_definitions
            if definition.unique_identifier in existing_assets
        },
        created_assets_by_unique_identifier=created_assets,
    )


def _dedupe_future_definitions(
    definitions: list[MsmFutureRegistrationDefinition],
) -> list[MsmFutureRegistrationDefinition]:
    deduped: dict[str, MsmFutureRegistrationDefinition] = {}
    for definition in definitions:
        existing = deduped.get(definition.unique_identifier)
        if existing is not None and existing != definition:
            raise RuntimeError(
                "Conflicting ms-markets Future registration definitions were provided "
                f"for {definition.unique_identifier!r}: {existing!r} != {definition!r}"
            )
        deduped[definition.unique_identifier] = definition
    return list(deduped.values())


def ensure_msm_future_assets(
    definitions: list[MsmFutureRegistrationDefinition],
    *,
    existing_assets_by_unique_identifier: dict[str, Any] | None = None,
    time_index: dt.datetime | None = None,
    publish_snapshots: bool = True,
) -> MsmAssetRegistrationResult:
    """Register futures through the typed ms-markets Future API."""

    if not definitions:
        return MsmAssetRegistrationResult(
            assets_by_unique_identifier={},
            existing_assets_by_unique_identifier={},
            created_assets_by_unique_identifier={},
        )

    deduped_definitions = _dedupe_future_definitions(definitions)
    existing_assets = dict(existing_assets_by_unique_identifier or {})
    Future = _load_msm_future_api()
    created_assets: dict[str, Any] = {}
    for definition in deduped_definitions:
        if definition.unique_identifier in existing_assets:
            continue
        future = Future.upsert(definition.payload)
        created_assets[future.unique_identifier] = future

    assets = {
        definition.unique_identifier: asset
        for definition in deduped_definitions
        if (
            asset := existing_assets.get(definition.unique_identifier)
            or created_assets.get(definition.unique_identifier)
        )
        is not None
    }
    if publish_snapshots:
        publish_msm_asset_registration_snapshots(
            [
                MsmAssetRegistrationDefinition(
                    unique_identifier=definition.unique_identifier,
                    asset_type="future",
                    snapshot=definition.snapshot,
                )
                for definition in deduped_definitions
            ],
            time_index=time_index,
        )

    return MsmAssetRegistrationResult(
        assets_by_unique_identifier=assets,
        existing_assets_by_unique_identifier={
            definition.unique_identifier: existing_assets[definition.unique_identifier]
            for definition in deduped_definitions
            if definition.unique_identifier in existing_assets
        },
        created_assets_by_unique_identifier=created_assets,
    )


def _dedupe_index_definitions(
    definitions: list[MsmIndexRegistrationDefinition],
) -> list[MsmIndexRegistrationDefinition]:
    deduped: dict[str, MsmIndexRegistrationDefinition] = {}
    for definition in definitions:
        existing = deduped.get(definition.unique_identifier)
        if existing is not None and existing != definition:
            raise RuntimeError(
                "Conflicting ms-markets Index registration definitions were provided "
                f"for {definition.unique_identifier!r}: {existing!r} != {definition!r}"
            )
        deduped[definition.unique_identifier] = definition
    return list(deduped.values())


def ensure_msm_indexes(
    definitions: list[MsmIndexRegistrationDefinition],
    *,
    existing_indexes_by_unique_identifier: dict[str, Any] | None = None,
) -> MsmIndexRegistrationResult:
    """Register ms-markets index reference rows through the project registry path."""

    if not definitions:
        return MsmIndexRegistrationResult(
            indexes_by_unique_identifier={},
            existing_indexes_by_unique_identifier={},
            created_indexes_by_unique_identifier={},
        )

    from msm.constants import INDEX_TYPE_CRYPTO, INDEX_TYPE_CRYPTO_DEFINITION

    deduped_definitions = _dedupe_index_definitions(definitions)
    existing_indexes = dict(existing_indexes_by_unique_identifier or {})
    missing_definitions = [
        definition
        for definition in deduped_definitions
        if definition.unique_identifier not in existing_indexes
    ]
    created_indexes: dict[str, Any] = {}
    if missing_definitions:
        # Underlying indexes are venue-observed reference prices, not formulas. Their
        # IndexType must exist before an Index can reference it.
        _load_msm_index_type_api().upsert(**INDEX_TYPE_CRYPTO_DEFINITION.as_payload())
        Index = _load_msm_index_api()
        for definition in missing_definitions:
            index = Index.upsert(
                unique_identifier=definition.unique_identifier,
                index_type=INDEX_TYPE_CRYPTO,
                display_name=definition.display_name,
                calculation_method="custom",
                value_format="decimal",
                metadata_json=definition.metadata_json,
            )
            created_indexes[index.unique_identifier] = index

    indexes = {
        definition.unique_identifier: index
        for definition in deduped_definitions
        if (
            index := existing_indexes.get(definition.unique_identifier)
            or created_indexes.get(definition.unique_identifier)
        )
        is not None
    }
    return MsmIndexRegistrationResult(
        indexes_by_unique_identifier=indexes,
        existing_indexes_by_unique_identifier={
            definition.unique_identifier: existing_indexes[definition.unique_identifier]
            for definition in deduped_definitions
            if definition.unique_identifier in existing_indexes
        },
        created_indexes_by_unique_identifier=created_indexes,
    )


__all__ = [
    "MsmCurrencySpotRegistrationDefinition",
    "MsmFutureRegistrationDefinition",
    "MsmIndexRegistrationDefinition",
    "MsmIndexRegistrationResult",
    "MsmAssetRegistrationDefinition",
    "MsmAssetRegistrationResult",
    "MsmAssetTypeDefinition",
    "ensure_msm_assets",
    "ensure_msm_asset_types",
    "ensure_msm_currency_spot_assets",
    "ensure_msm_future_assets",
    "ensure_msm_indexes",
    "publish_msm_asset_registration_snapshots",
    "query_msm_assets_by_unique_identifier",
]
