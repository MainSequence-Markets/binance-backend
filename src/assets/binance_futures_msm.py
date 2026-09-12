from __future__ import annotations

import datetime as dt
import json
import uuid
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..settings import (
    BINANCE_COINM_FUTURES_TYPE,
    BINANCE_FUTURES_TYPE,
    BINANCE_VENUE,
    COINM_PERPETUAL_CONTRACT_TYPE,
    PERPETUAL_CONTRACT_TYPE,
)
from .binance_spot import build_currency_unique_identifier
from .msm_asset_registry import (
    MsmAssetRegistrationDefinition,
    MsmAssetTypeDefinition,
    MsmFutureRegistrationDefinition,
    MsmIndexRegistrationDefinition,
    ensure_msm_assets,
    ensure_msm_future_assets,
    ensure_msm_indexes,
)
from .msm_runtime import create_futures_markets_runtime

MSM_CURRENCY_ASSET_TYPE = "currency"
MSM_FUTURE_ASSET_TYPE = "future"
BINANCE_UNDERLYING_INDEX_SUFFIX = "__BINANCE_INDEX"


class BinanceUnderlyingIndexDefinition(BaseModel):
    unique_identifier: str
    display_name: str
    provider: str = BINANCE_VENUE
    metadata_json: dict[str, Any]
    base_asset_symbol: str
    quote_asset_symbol: str
    pair: str


class BinanceFuturesRegistrationResolution(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    existing_currency_uids_by_unique_identifier: dict[str, uuid.UUID] = Field(
        default_factory=dict
    )
    missing_currency_unique_identifiers: list[str] = Field(default_factory=list)
    existing_index_uids_by_unique_identifier: dict[str, uuid.UUID] = Field(
        default_factory=dict
    )
    missing_indexes: list[BinanceUnderlyingIndexDefinition] = Field(default_factory=list)
    existing_future_uids_by_unique_identifier: dict[str, uuid.UUID] = Field(
        default_factory=dict
    )
    missing_futures: list[Any] = Field(default_factory=list)
    conflicting_assets_by_unique_identifier: dict[str, dict[str, Any]] = Field(
        default_factory=dict
    )
    existing_assets_by_unique_identifier: dict[str, Any] = Field(
        default_factory=dict,
        exclude=True,
    )
    existing_indexes_by_unique_identifier: dict[str, Any] = Field(
        default_factory=dict,
        exclude=True,
    )
    existing_future_details_by_asset_uid: dict[uuid.UUID, dict[str, Any]] = Field(
        default_factory=dict,
        exclude=True,
    )

    @property
    def has_conflicts(self) -> bool:
        return bool(self.conflicting_assets_by_unique_identifier)

    def summary(self) -> dict[str, int]:
        return {
            "existing_currency_references": len(self.existing_currency_uids_by_unique_identifier),
            "currency_references_to_create": len(self.missing_currency_unique_identifiers),
            "existing_underlying_indexes": len(self.existing_index_uids_by_unique_identifier),
            "underlying_indexes_to_create": len(self.missing_indexes),
            "existing_futures": len(self.existing_future_uids_by_unique_identifier),
            "futures_to_create": len(self.missing_futures),
            "conflicting_assets": len(self.conflicting_assets_by_unique_identifier),
        }


def build_binance_underlying_index_unique_identifier(
    base_asset_symbol: str,
    quote_asset_symbol: str,
) -> str:
    return (
        f"{base_asset_symbol.strip().upper()}/{quote_asset_symbol.strip().upper()}"
        f"{BINANCE_UNDERLYING_INDEX_SUFFIX}"
    )


def build_binance_underlying_index_definition(contract: Any) -> BinanceUnderlyingIndexDefinition:
    base_symbol = contract.base_asset_symbol.upper()
    quote_symbol = contract.quote_asset_symbol.upper()
    pair = str(getattr(contract, "pair", f"{base_symbol}{quote_symbol}")).upper()
    unique_identifier = build_binance_underlying_index_unique_identifier(
        base_symbol,
        quote_symbol,
    )
    return BinanceUnderlyingIndexDefinition(
        unique_identifier=unique_identifier,
        display_name=f"Binance {base_symbol}/{quote_symbol} Index",
        metadata_json={
            "pair": pair,
            "base_asset_symbol": base_symbol,
            "quote_asset_symbol": quote_symbol,
        },
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        pair=pair,
    )


def build_binance_underlying_index_definitions(
    contracts: Iterable[Any],
) -> dict[str, BinanceUnderlyingIndexDefinition]:
    definitions: dict[str, BinanceUnderlyingIndexDefinition] = {}
    for contract in contracts:
        definition = build_binance_underlying_index_definition(contract)
        existing = definitions.get(definition.unique_identifier)
        if existing is not None and existing.metadata_json != definition.metadata_json:
            raise ValueError(
                "Conflicting Binance underlying index definitions for "
                f"{definition.unique_identifier!r}: {existing.metadata_json!r} vs "
                f"{definition.metadata_json!r}."
            )
        definitions[definition.unique_identifier] = definition
    return definitions


def shared_currency_reference_unique_identifier(asset_symbol: str) -> str:
    return build_currency_unique_identifier(asset_symbol.strip().upper())


def _coerce_uuid(value: uuid.UUID | str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def _normalize_timestamp(value: dt.datetime | None) -> dt.datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _contracts_from_plan(plan: Any) -> list[Any]:
    contracts: list[Any] = []
    contracts.extend(getattr(plan, "perpetuals", []) or [])
    contracts.extend(getattr(plan, "delivery_futures", []) or [])
    return contracts


def _required_currency_reference_identifiers(contracts: Iterable[Any]) -> dict[str, str]:
    references_by_symbol: dict[str, str] = {}
    for contract in contracts:
        margin_symbol = contract.margin_asset_symbol.upper()
        references_by_symbol[margin_symbol] = shared_currency_reference_unique_identifier(
            margin_symbol
        )
    return references_by_symbol


def _load_msm_apis() -> tuple[Any, Any, Any, Any]:
    from msm.api.assets import Asset, AssetType
    from msm.api.derivatives import Future
    from msm.api.indices import Index

    return Asset, AssetType, Future, Index


def _load_query_helpers() -> tuple[Any, Any]:
    from msm.api.base import operation_result_rows
    from msm.repositories.crud import search_model

    return operation_result_rows, search_model


def _query_existing_assets_by_unique_identifier(
    unique_identifiers: list[str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    if not unique_identifiers:
        return {}

    create_futures_markets_runtime(timeout=timeout)
    Asset, _, _, _ = _load_msm_apis()
    operation_result_rows, search_model = _load_query_helpers()
    query_identifiers = sorted(set(unique_identifiers))
    result = search_model(
        Asset._active_context(),
        model=Asset.__table__,
        in_filters={"unique_identifier": query_identifiers},
        limit=max(500, len(query_identifiers)),
    )
    return {
        asset.unique_identifier: asset
        for asset in (
            Asset.model_validate(row) for row in operation_result_rows(result)
        )
    }


def _query_assets_by_uid(
    asset_uids: Iterable[uuid.UUID | str],
    *,
    timeout: float | None = None,
) -> dict[uuid.UUID, Any]:
    normalized_uids = sorted({_coerce_uuid(asset_uid) for asset_uid in asset_uids}, key=str)
    if not normalized_uids:
        return {}

    create_futures_markets_runtime(timeout=timeout)
    Asset, _, _, _ = _load_msm_apis()
    operation_result_rows, search_model = _load_query_helpers()
    result = search_model(
        Asset._active_context(),
        model=Asset.__table__,
        in_filters={"uid": normalized_uids},
        limit=max(500, len(normalized_uids)),
    )
    return {
        _coerce_uuid(asset.uid): asset
        for asset in (
            Asset.model_validate(row) for row in operation_result_rows(result)
        )
    }


def _query_existing_indexes_by_unique_identifier(
    unique_identifiers: list[str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    if not unique_identifiers:
        return {}

    create_futures_markets_runtime(timeout=timeout)
    _, _, _, Index = _load_msm_apis()
    operation_result_rows, search_model = _load_query_helpers()
    query_identifiers = sorted(set(unique_identifiers))
    result = search_model(
        Index._active_context(),
        model=Index.__table__,
        in_filters={"unique_identifier": query_identifiers},
        limit=max(500, len(query_identifiers)),
    )
    return {
        index.unique_identifier: index
        for index in (
            Index.model_validate(row) for row in operation_result_rows(result)
        )
    }


def _query_future_details_by_asset_uid(
    asset_uids: Iterable[uuid.UUID | str],
    *,
    timeout: float | None = None,
) -> dict[uuid.UUID, dict[str, Any]]:
    normalized_uids = sorted({_coerce_uuid(asset_uid) for asset_uid in asset_uids}, key=str)
    if not normalized_uids:
        return {}

    create_futures_markets_runtime(timeout=timeout)
    _, _, Future, _ = _load_msm_apis()
    operation_result_rows, search_model = _load_query_helpers()
    from msm.models import FutureAssetDetailsTable

    result = search_model(
        Future._active_context(),
        model=FutureAssetDetailsTable,
        in_filters={"asset_uid": normalized_uids},
        limit=max(500, len(normalized_uids)),
    )
    return {
        _coerce_uuid(row["asset_uid"]): row
        for row in operation_result_rows(result)
    }


def query_future_details_by_asset_uid(
    asset_uids: Iterable[uuid.UUID | str],
    *,
    timeout: float | None = None,
) -> dict[uuid.UUID, dict[str, Any]]:
    """Return registered generic Future detail rows keyed by canonical Asset UID."""

    return _query_future_details_by_asset_uid(asset_uids, timeout=timeout)


def _query_future_details_by_underlying_index_uid(
    index_uids: Iterable[uuid.UUID | str],
    *,
    timeout: float | None = None,
) -> list[dict[str, Any]]:
    normalized_uids = sorted({_coerce_uuid(index_uid) for index_uid in index_uids}, key=str)
    if not normalized_uids:
        return []

    create_futures_markets_runtime(timeout=timeout)
    _, _, Future, _ = _load_msm_apis()
    operation_result_rows, search_model = _load_query_helpers()
    from msm.models import FutureAssetDetailsTable

    result = search_model(
        Future._active_context(),
        model=FutureAssetDetailsTable,
        in_filters={"underlying_index_uid": normalized_uids},
        limit=max(500, len(normalized_uids) * 20),
    )
    return operation_result_rows(result)


def _json_equal(left: Any, right: Any) -> bool:
    return json.dumps(left, sort_keys=True, default=str) == json.dumps(
        right,
        sort_keys=True,
        default=str,
    )


def _validate_existing_index(
    definition: BinanceUnderlyingIndexDefinition,
    existing_index: Any,
) -> dict[str, Any] | None:
    expected_metadata = definition.metadata_json
    actual_metadata = existing_index.metadata_json or {}
    relevant_actual_metadata = {
        key: actual_metadata.get(key)
        for key in ("pair", "base_asset_symbol", "quote_asset_symbol")
        if key in actual_metadata
    }
    if relevant_actual_metadata and not _json_equal(
        relevant_actual_metadata,
        expected_metadata,
    ):
        return {
            "reason": "existing_underlying_index_metadata_mismatch",
            "existing_index_uid": str(existing_index.uid),
            "expected_metadata_json": expected_metadata,
            "existing_metadata_json": actual_metadata,
        }
    return None


def _is_usdm_contract(contract: Any) -> bool:
    return (
        getattr(getattr(contract, "pricing_configuration", None), "futures_type", None)
        == BINANCE_FUTURES_TYPE
    )


def _is_coinm_contract(contract: Any) -> bool:
    return (
        getattr(getattr(contract, "pricing_configuration", None), "futures_type", None)
        == BINANCE_COINM_FUTURES_TYPE
    )


def _is_perpetual_contract(contract: Any) -> bool:
    return getattr(contract, "contract_type", None) in {
        PERPETUAL_CONTRACT_TYPE,
        COINM_PERPETUAL_CONTRACT_TYPE,
    }


def _future_kind(contract: Any) -> str:
    return "PERPETUAL" if _is_perpetual_contract(contract) else "EXPIRING"


def _settlement_model(contract: Any) -> str:
    if _is_usdm_contract(contract):
        return "LINEAR"
    if _is_coinm_contract(contract):
        return "INVERSE"
    raise ValueError(
        f"Unsupported Binance futures type for {contract.unique_identifier!r}: "
        f"{getattr(getattr(contract, 'pricing_configuration', None), 'futures_type', None)!r}."
    )


def _contract_size(contract: Any) -> Decimal:
    explicit_size = getattr(contract, "contract_size", None)
    if explicit_size is not None:
        return Decimal(str(explicit_size))
    if _is_usdm_contract(contract):
        return Decimal("1")
    raise ValueError(
        "Missing Binance contract_size for non-USD-M futures contract "
        f"{contract.unique_identifier!r}."
    )


def _contract_unit(contract: Any) -> str:
    if _is_usdm_contract(contract):
        return contract.base_asset_symbol.upper()
    if _is_coinm_contract(contract):
        return contract.quote_asset_symbol.upper()
    raise ValueError(f"Unsupported Binance futures contract {contract.unique_identifier!r}.")


def _future_relation_key_from_payload(payload: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        payload["kind"],
        str(payload["underlying_index_uid"]),
        payload["quote_unit"],
        str(payload["settlement_asset"]),
        str(payload["margin_asset"]),
        payload["settlement_model"],
        payload["settlement_method"],
        str(payload["contract_size"]),
        payload["contract_unit"],
        _normalize_timestamp(payload.get("expires_at")),
        _normalize_timestamp(payload.get("settles_at")),
    )


def _future_relation_key_from_row(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        row["kind"],
        str(row["underlying_index_uid"]),
        row["quote_unit"],
        str(row["settlement_asset"]),
        str(row["margin_asset"]),
        row["settlement_model"],
        row["settlement_method"],
        str(Decimal(str(row["contract_size"]))),
        row["contract_unit"],
        _normalize_timestamp(row.get("expires_at")),
        _normalize_timestamp(row.get("settles_at")),
    )


def build_future_upsert_payload(
    contract: Any,
    *,
    currency_assets_by_unique_identifier: Mapping[str, Any],
    indexes_by_unique_identifier: Mapping[str, Any],
) -> dict[str, Any]:
    index_unique_identifier = build_binance_underlying_index_unique_identifier(
        contract.base_asset_symbol,
        contract.quote_asset_symbol,
    )
    margin_currency_unique_identifier = shared_currency_reference_unique_identifier(
        contract.margin_asset_symbol
    )
    margin_currency = currency_assets_by_unique_identifier[margin_currency_unique_identifier]
    index_row = indexes_by_unique_identifier[index_unique_identifier]
    delivery_date = _normalize_timestamp(getattr(contract, "delivery_date", None))
    is_perpetual = _is_perpetual_contract(contract)
    return {
        "unique_identifier": contract.unique_identifier,
        "kind": _future_kind(contract),
        "underlying_index_uid": index_row.uid,
        "quote_unit": contract.quote_asset_symbol.upper(),
        "settlement_asset": margin_currency.uid,
        "margin_asset": margin_currency.uid,
        "settlement_model": _settlement_model(contract),
        "settlement_method": "CASH",
        "contract_size": _contract_size(contract),
        "contract_unit": _contract_unit(contract),
        "expires_at": None if is_perpetual else delivery_date,
        "settles_at": None if is_perpetual else delivery_date,
        "metadata": None,
    }


def _detect_future_detail_conflicts(
    *,
    contracts: list[Any],
    existing_future_assets_by_unique_identifier: Mapping[str, Any],
    existing_future_details_by_asset_uid: Mapping[uuid.UUID, dict[str, Any]],
    currency_assets_by_unique_identifier: Mapping[str, Any],
    indexes_by_unique_identifier: Mapping[str, Any],
    timeout: float | None,
) -> dict[str, dict[str, Any]]:
    conflicts: dict[str, dict[str, Any]] = {}
    planned_payloads_by_unique_identifier: dict[str, dict[str, Any]] = {}
    planned_relation_keys_by_unique_identifier: dict[str, tuple[Any, ...]] = {}
    for contract in contracts:
        margin_currency_unique_identifier = shared_currency_reference_unique_identifier(
            contract.margin_asset_symbol
        )
        index_unique_identifier = build_binance_underlying_index_unique_identifier(
            contract.base_asset_symbol,
            contract.quote_asset_symbol,
        )
        if (
            margin_currency_unique_identifier not in currency_assets_by_unique_identifier
            or index_unique_identifier not in indexes_by_unique_identifier
        ):
            continue
        payload = build_future_upsert_payload(
            contract,
            currency_assets_by_unique_identifier=currency_assets_by_unique_identifier,
            indexes_by_unique_identifier=indexes_by_unique_identifier,
        )
        planned_payloads_by_unique_identifier[contract.unique_identifier] = payload
        planned_relation_keys_by_unique_identifier[contract.unique_identifier] = (
            _future_relation_key_from_payload(payload)
        )

    for contract in contracts:
        existing_asset = existing_future_assets_by_unique_identifier.get(
            contract.unique_identifier
        )
        if existing_asset is None:
            continue
        detail_row = existing_future_details_by_asset_uid.get(_coerce_uuid(existing_asset.uid))
        if detail_row is None:
            conflicts[contract.unique_identifier] = {
                "reason": "existing_future_missing_detail_row",
                "existing_asset_uid": str(existing_asset.uid),
            }
            continue
        planned_key = planned_relation_keys_by_unique_identifier.get(
            contract.unique_identifier
        )
        if planned_key is None:
            missing_references: list[str] = []
            margin_currency_unique_identifier = shared_currency_reference_unique_identifier(
                contract.margin_asset_symbol
            )
            index_unique_identifier = build_binance_underlying_index_unique_identifier(
                contract.base_asset_symbol,
                contract.quote_asset_symbol,
            )
            if margin_currency_unique_identifier not in currency_assets_by_unique_identifier:
                missing_references.append(margin_currency_unique_identifier)
            if index_unique_identifier not in indexes_by_unique_identifier:
                missing_references.append(index_unique_identifier)
            conflicts[contract.unique_identifier] = {
                "reason": "existing_future_planned_relation_unresolved",
                "existing_asset_uid": str(existing_asset.uid),
                "missing_planned_reference_unique_identifiers": missing_references,
            }
            continue
        actual_key = _future_relation_key_from_row(detail_row)
        if actual_key != planned_key:
            conflicts[contract.unique_identifier] = {
                "reason": "existing_future_detail_relation_mismatch",
                "existing_asset_uid": str(existing_asset.uid),
                "expected_relation": [str(value) for value in planned_key],
                "actual_relation": [str(value) for value in actual_key],
            }

    relation_rows = _query_future_details_by_underlying_index_uid(
        [
            payload["underlying_index_uid"]
            for payload in planned_payloads_by_unique_identifier.values()
        ],
        timeout=timeout,
    )
    relation_rows_by_key = {
        _future_relation_key_from_row(row): row for row in relation_rows
    }
    related_assets_by_uid = _query_assets_by_uid(
        [row["asset_uid"] for row in relation_rows],
        timeout=timeout,
    )
    for unique_identifier, planned_key in planned_relation_keys_by_unique_identifier.items():
        relation_row = relation_rows_by_key.get(planned_key)
        if relation_row is None:
            continue
        relation_asset_uid = _coerce_uuid(relation_row["asset_uid"])
        existing_asset = related_assets_by_uid.get(relation_asset_uid)
        if existing_asset is None:
            conflicts[unique_identifier] = {
                "reason": "existing_future_relation_missing_asset_row",
                "relation_asset_uid": str(relation_asset_uid),
            }
            continue
        if existing_asset.unique_identifier != unique_identifier:
            conflicts[unique_identifier] = {
                "reason": "equivalent_future_exists_with_different_unique_identifier",
                "existing_asset_uid": str(existing_asset.uid),
                "existing_unique_identifier": existing_asset.unique_identifier,
            }

    return conflicts


def resolve_binance_futures_registration_plan(
    plan: Any,
    *,
    timeout: float | None = None,
) -> BinanceFuturesRegistrationResolution:
    contracts = _contracts_from_plan(plan)
    index_definitions_by_uid = build_binance_underlying_index_definitions(contracts)
    currency_references_by_symbol = _required_currency_reference_identifiers(contracts)
    currency_unique_identifiers = list(currency_references_by_symbol.values())
    future_unique_identifiers = [contract.unique_identifier for contract in contracts]

    existing_assets_by_uid = _query_existing_assets_by_unique_identifier(
        [*currency_unique_identifiers, *future_unique_identifiers],
        timeout=timeout,
    )
    existing_indexes_by_uid = _query_existing_indexes_by_unique_identifier(
        list(index_definitions_by_uid),
        timeout=timeout,
    )

    existing_currency_uids_by_uid: dict[str, uuid.UUID] = {}
    missing_currency_uids: list[str] = []
    conflicts_by_uid: dict[str, dict[str, Any]] = {}
    for unique_identifier in currency_unique_identifiers:
        existing_asset = existing_assets_by_uid.get(unique_identifier)
        if existing_asset is None:
            missing_currency_uids.append(unique_identifier)
            continue
        if existing_asset.asset_type != MSM_CURRENCY_ASSET_TYPE:
            conflicts_by_uid[unique_identifier] = {
                "reason": "existing_asset_has_wrong_asset_type",
                "expected_asset_type": MSM_CURRENCY_ASSET_TYPE,
                "existing_asset_uid": str(existing_asset.uid),
                "existing_asset_type": existing_asset.asset_type,
            }
            continue
        existing_currency_uids_by_uid[unique_identifier] = _coerce_uuid(existing_asset.uid)

    existing_index_uids_by_uid: dict[str, uuid.UUID] = {}
    missing_indexes: list[BinanceUnderlyingIndexDefinition] = []
    for unique_identifier, definition in index_definitions_by_uid.items():
        existing_index = existing_indexes_by_uid.get(unique_identifier)
        if existing_index is None:
            missing_indexes.append(definition)
            continue
        index_conflict = _validate_existing_index(definition, existing_index)
        if index_conflict is not None:
            conflicts_by_uid[unique_identifier] = index_conflict
            continue
        existing_index_uids_by_uid[unique_identifier] = _coerce_uuid(existing_index.uid)

    existing_future_assets_by_uid: dict[str, Any] = {}
    existing_future_uids_by_uid: dict[str, uuid.UUID] = {}
    missing_futures: list[Any] = []
    for contract in contracts:
        existing_asset = existing_assets_by_uid.get(contract.unique_identifier)
        if existing_asset is None:
            missing_futures.append(contract)
            continue
        if existing_asset.asset_type != MSM_FUTURE_ASSET_TYPE:
            conflicts_by_uid[contract.unique_identifier] = {
                "reason": "existing_asset_has_wrong_asset_type",
                "expected_asset_type": MSM_FUTURE_ASSET_TYPE,
                "existing_asset_uid": str(existing_asset.uid),
                "existing_asset_type": existing_asset.asset_type,
            }
            continue
        existing_future_assets_by_uid[contract.unique_identifier] = existing_asset
        existing_future_uids_by_uid[contract.unique_identifier] = _coerce_uuid(
            existing_asset.uid
        )

    existing_future_details_by_asset_uid = _query_future_details_by_asset_uid(
        [asset.uid for asset in existing_future_assets_by_uid.values()],
        timeout=timeout,
    )
    comparable_currency_assets_by_uid = {
        unique_identifier: existing_assets_by_uid[unique_identifier]
        for unique_identifier in existing_currency_uids_by_uid
    }
    comparable_indexes_by_uid = {
        unique_identifier: existing_indexes_by_uid[unique_identifier]
        for unique_identifier in existing_index_uids_by_uid
    }
    conflicts_by_uid.update(
        _detect_future_detail_conflicts(
            contracts=contracts,
            existing_future_assets_by_unique_identifier=existing_future_assets_by_uid,
            existing_future_details_by_asset_uid=existing_future_details_by_asset_uid,
            currency_assets_by_unique_identifier=comparable_currency_assets_by_uid,
            indexes_by_unique_identifier=comparable_indexes_by_uid,
            timeout=timeout,
        )
    )

    return BinanceFuturesRegistrationResolution(
        existing_currency_uids_by_unique_identifier=existing_currency_uids_by_uid,
        missing_currency_unique_identifiers=missing_currency_uids,
        existing_index_uids_by_unique_identifier=existing_index_uids_by_uid,
        missing_indexes=missing_indexes,
        existing_future_uids_by_unique_identifier=existing_future_uids_by_uid,
        missing_futures=missing_futures,
        conflicting_assets_by_unique_identifier=conflicts_by_uid,
        existing_assets_by_unique_identifier=existing_assets_by_uid,
        existing_indexes_by_unique_identifier=existing_indexes_by_uid,
        existing_future_details_by_asset_uid=existing_future_details_by_asset_uid,
    )


def resolve_registered_futures_assets_by_unique_identifier(
    unique_identifiers: list[str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    existing_assets_by_uid = _query_existing_assets_by_unique_identifier(
        unique_identifiers,
        timeout=timeout,
    )
    missing_unique_identifiers = [
        unique_identifier
        for unique_identifier in unique_identifiers
        if unique_identifier not in existing_assets_by_uid
    ]
    if missing_unique_identifiers:
        raise ValueError(
            "The futures category can only reference registered ms-markets Future "
            f"assets. Missing futures assets: {missing_unique_identifiers!r}."
        )

    wrong_type_assets = {
        unique_identifier: asset.asset_type
        for unique_identifier, asset in existing_assets_by_uid.items()
        if asset.asset_type != MSM_FUTURE_ASSET_TYPE
    }
    if wrong_type_assets:
        raise ValueError(
            "The futures category can only reference AssetTable rows with "
            f"asset_type={MSM_FUTURE_ASSET_TYPE!r}. Wrong asset types: {wrong_type_assets!r}."
        )

    return {
        unique_identifier: existing_assets_by_uid[unique_identifier]
        for unique_identifier in unique_identifiers
    }


def register_binance_futures_assets(
    plan: Any,
    *,
    timeout: float | None = None,
    attach_pricing_details: bool = False,
    pricing_details_date: dt.datetime | None = None,
    registration_resolution: BinanceFuturesRegistrationResolution | None = None,
) -> dict[str, dict[str, Any]]:
    del pricing_details_date
    if attach_pricing_details:
        raise NotImplementedError(
            "Futures pricing-details attachment still depends on the legacy custom-asset "
            "snapshot path. The migrated futures path writes ms-markets Future rows and "
            "BinanceAssetCharacteristics sidecar metadata instead."
        )

    contracts = _contracts_from_plan(plan)
    registration_resolution = registration_resolution or resolve_binance_futures_registration_plan(
        plan,
        timeout=timeout,
    )
    if registration_resolution.has_conflicts:
        raise RuntimeError(
            "Conflicting existing ms-markets futures assets were found for the planned registration:\n"
            + json.dumps(
                registration_resolution.conflicting_assets_by_unique_identifier,
                indent=2,
                sort_keys=True,
            )
    )

    futures_runtime = create_futures_markets_runtime(timeout=timeout)

    existing_currencies_by_uid = {
        unique_identifier: registration_resolution.existing_assets_by_unique_identifier[unique_identifier]
        for unique_identifier in registration_resolution.existing_currency_uids_by_unique_identifier
    }
    currency_registration = ensure_msm_assets(
        [
            MsmAssetRegistrationDefinition(
                unique_identifier=unique_identifier,
                asset_type=MSM_CURRENCY_ASSET_TYPE,
            )
            for unique_identifier in sorted(
                {
                    *registration_resolution.existing_currency_uids_by_unique_identifier,
                    *registration_resolution.missing_currency_unique_identifiers,
                }
            )
        ],
        asset_types=[
            MsmAssetTypeDefinition(
                asset_type=MSM_CURRENCY_ASSET_TYPE,
                display_name="Currency",
                description="Currency asset.",
            )
        ],
        existing_assets_by_unique_identifier=existing_currencies_by_uid,
        time_index=getattr(plan, "generated_at", None),
    )
    created_currencies_by_uid = currency_registration.created_assets_by_unique_identifier
    currencies_by_uid = currency_registration.assets_by_unique_identifier

    existing_indexes_by_uid = {
        unique_identifier: registration_resolution.existing_indexes_by_unique_identifier[unique_identifier]
        for unique_identifier in registration_resolution.existing_index_uids_by_unique_identifier
    }
    index_registration = ensure_msm_indexes(
        [
            MsmIndexRegistrationDefinition(
                unique_identifier=definition.unique_identifier,
                display_name=definition.display_name,
                provider=definition.provider,
                metadata_json=definition.metadata_json,
            )
            for definition in registration_resolution.missing_indexes
        ],
        existing_indexes_by_unique_identifier=existing_indexes_by_uid,
    )
    created_indexes_by_uid = index_registration.created_indexes_by_unique_identifier
    indexes_by_uid = {
        **existing_indexes_by_uid,
        **created_indexes_by_uid,
    }

    existing_futures_by_uid = {
        unique_identifier: registration_resolution.existing_assets_by_unique_identifier[unique_identifier]
        for unique_identifier in registration_resolution.existing_future_uids_by_unique_identifier
    }
    future_registration = ensure_msm_future_assets(
        [
            MsmFutureRegistrationDefinition(
                unique_identifier=contract.unique_identifier,
                payload=build_future_upsert_payload(
                    contract,
                    currency_assets_by_unique_identifier=currencies_by_uid,
                    indexes_by_unique_identifier=indexes_by_uid,
                ),
                snapshot={
                    "symbol": contract.symbol,
                    "asset_ticker_group_id": contract.base_asset_symbol.upper()[:12],
                },
            )
            for contract in contracts
        ],
        existing_assets_by_unique_identifier=existing_futures_by_uid,
        time_index=getattr(plan, "generated_at", None),
    )
    created_futures_by_uid = future_registration.created_assets_by_unique_identifier
    futures_by_uid = future_registration.assets_by_unique_identifier

    from .binance_asset_characteristics import (
        attach_current_snapshot_from_binance_characteristics,
        write_binance_futures_asset_characteristics,
    )

    written_characteristics = write_binance_futures_asset_characteristics(
        plan=plan,
        futures_by_unique_identifier=futures_by_uid,
        futures_runtime=futures_runtime,
        source_retrieved_at=getattr(plan, "generated_at", None),
        timeout=timeout,
    )
    if isinstance(written_characteristics, dict):
        for unique_identifier, asset in futures_by_uid.items():
            characteristics = written_characteristics.get(unique_identifier)
            if characteristics is not None:
                attach_current_snapshot_from_binance_characteristics(
                    asset,
                    characteristics,
                )

    return {
        "currency_references": currencies_by_uid,
        "underlying_indexes": indexes_by_uid,
        "futures": futures_by_uid,
        "existing_currency_references": existing_currencies_by_uid,
        "created_currency_references": created_currencies_by_uid,
        "existing_underlying_indexes": existing_indexes_by_uid,
        "created_underlying_indexes": created_indexes_by_uid,
        "existing_futures": existing_futures_by_uid,
        "created_futures": created_futures_by_uid,
        "contracts": {
            contract.unique_identifier: futures_by_uid[contract.unique_identifier]
            for contract in contracts
        },
    }


__all__ = [
    "BINANCE_UNDERLYING_INDEX_SUFFIX",
    "BinanceFuturesRegistrationResolution",
    "BinanceUnderlyingIndexDefinition",
    "MSM_CURRENCY_ASSET_TYPE",
    "MSM_FUTURE_ASSET_TYPE",
    "build_binance_underlying_index_definition",
    "build_binance_underlying_index_definitions",
    "build_binance_underlying_index_unique_identifier",
    "build_future_upsert_payload",
    "query_future_details_by_asset_uid",
    "register_binance_futures_assets",
    "resolve_registered_futures_assets_by_unique_identifier",
    "resolve_binance_futures_registration_plan",
    "shared_currency_reference_unique_identifier",
]
