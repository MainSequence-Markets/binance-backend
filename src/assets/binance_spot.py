from __future__ import annotations

import datetime as dt
import json
import uuid
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from ..extractors.market_cap import extract_market_cap_symbols
from ..settings import (
    BINANCE_EXCHANGE_CODE,
    BINANCE_MARKET_TYPE,
    BINANCE_SPOT_EXCHANGE_INFO_URL,
    BINANCE_UID_SUFFIX,
    BINANCE_VENUE,
    DEFAULT_CRYPTO_MARKET_SECTOR,
    DEFAULT_CRYPTO_SECURITY_TYPE,
    DEFAULT_CRYPTO_SECURITY_TYPE_2,
)
from ..stablecoins import STABLE_COINS_SYMBOLS
from .msm_runtime import create_spot_markets_runtime
from .binance_asset_characteristics import (
    attach_current_snapshot_from_binance_characteristics,
    write_binance_spot_asset_characteristics,
)
from .binance_spot_source import (
    BinanceSpotSymbol,
    fetch_binance_spot_exchange_info,
    find_binance_spot_symbol,
    load_binance_spot_symbols,
    select_top_market_cap_spot_symbols,
)
from .msm_asset_registry import (
    MsmAssetRegistrationDefinition,
    MsmCurrencySpotRegistrationDefinition,
    MsmAssetTypeDefinition,
    ensure_msm_assets,
    ensure_msm_currency_spot_assets,
)

if TYPE_CHECKING:
    import mainsequence.client as msc


class BinanceAssetKind(StrEnum):
    CURRENCY = "currency"
    SPOT = "spot"


MSM_CURRENCY_ASSET_TYPE = "currency"
MSM_CURRENCY_SPOT_ASSET_TYPE = "currency_spot"


class BinancePricingConfiguration(BaseModel):
    asset_kind: BinanceAssetKind
    venue: str = BINANCE_VENUE
    market_type: str = BINANCE_MARKET_TYPE
    unique_identifier: str
    base_asset: str
    quote_asset: str | None = None
    base_asset_symbol: str
    quote_asset_symbol: str | None = None
    binance_symbol: str | None = None

    def to_backend_payload(
        self,
        *,
        asset_id: int | None = None,
        pricing_details_date: dt.datetime | None = None,
    ) -> dict[str, Any]:
        as_of = pricing_details_date or dt.datetime.now(dt.timezone.utc)
        if as_of.tzinfo is None:
            as_of = as_of.replace(tzinfo=dt.timezone.utc)
        else:
            as_of = as_of.astimezone(dt.timezone.utc)

        instrument_payload = {
            "instrument_type": "binance_spot_asset",
            "asset_kind": self.asset_kind.value,
            "venue": self.venue,
            "market_type": self.market_type,
            "unique_identifier": self.unique_identifier,
            "base_asset": self.base_asset,
            "quote_asset": self.quote_asset,
            "base_asset_symbol": self.base_asset_symbol,
            "quote_asset_symbol": self.quote_asset_symbol,
            "binance_symbol": self.binance_symbol,
        }
        if asset_id is not None:
            instrument_payload["main_sequence_asset_id"] = asset_id

        return {
            "instrument": instrument_payload,
            "pricing_details_date": as_of.timestamp(),
        }


class BinanceCurrencyAssetDefinition(BaseModel):
    asset_symbol: str
    unique_identifier: str
    pricing_configuration: BinancePricingConfiguration

    def to_mainsequence_payload(self) -> dict[str, Any]:
        return {
            "unique_identifier": self.unique_identifier,
            "is_tradable": False,
            "security_type": DEFAULT_CRYPTO_SECURITY_TYPE,
            "security_type_2": DEFAULT_CRYPTO_SECURITY_TYPE_2,
            "security_market_sector": DEFAULT_CRYPTO_MARKET_SECTOR,
            "snapshot": {
                "name": f"Binance Currency {self.asset_symbol}",
                "ticker": self.asset_symbol,
                "exchange_code": BINANCE_EXCHANGE_CODE,
                "asset_ticker_group_id": self.asset_symbol[:12],
                "venue_specific_properties": {
                    "venue": BINANCE_VENUE,
                    "market_type": BINANCE_MARKET_TYPE,
                    "asset_kind": BinanceAssetKind.CURRENCY.value,
                    "pricing_configuration": self.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                },
            },
        }


class BinanceSpotPairAssetDefinition(BaseModel):
    symbol: str
    status: str
    unique_identifier: str
    base_asset_symbol: str
    quote_asset_symbol: str
    base_asset_unique_identifier: str
    quote_asset_unique_identifier: str
    base_asset_precision: int
    quote_asset_precision: int
    is_spot_trading_allowed: bool
    is_margin_trading_allowed: bool
    pricing_configuration: BinancePricingConfiguration

    def to_mainsequence_payload(self) -> dict[str, Any]:
        return {
            "unique_identifier": self.unique_identifier,
            "is_tradable": self.is_spot_trading_allowed and self.status == "TRADING",
            "security_type": DEFAULT_CRYPTO_SECURITY_TYPE,
            "security_type_2": DEFAULT_CRYPTO_SECURITY_TYPE_2,
            "security_market_sector": DEFAULT_CRYPTO_MARKET_SECTOR,
            "snapshot": {
                "name": f"Binance Spot {self.base_asset_symbol}/{self.quote_asset_symbol}",
                "ticker": f"{self.base_asset_symbol}/{self.quote_asset_symbol}",
                "exchange_code": BINANCE_EXCHANGE_CODE,
                "asset_ticker_group_id": self.base_asset_symbol[:12],
                "venue_specific_properties": {
                    "venue": BINANCE_VENUE,
                    "market_type": BINANCE_MARKET_TYPE,
                    "asset_kind": BinanceAssetKind.SPOT.value,
                    "binance_symbol": self.symbol,
                    "status": self.status,
                    "base_asset": self.base_asset_unique_identifier,
                    "quote_asset": self.quote_asset_unique_identifier,
                    "base_asset_precision": self.base_asset_precision,
                    "quote_asset_precision": self.quote_asset_precision,
                    "is_margin_trading_allowed": self.is_margin_trading_allowed,
                    "pricing_configuration": self.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                },
            },
        }


class BinanceSpotRegistrationPlan(BaseModel):
    generated_at: dt.datetime = Field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc),
    )
    currencies: list[BinanceCurrencyAssetDefinition]
    spot_pairs: list[BinanceSpotPairAssetDefinition]

    def summary(self) -> dict[str, int]:
        return {
            "currency_assets": len(self.currencies),
            "spot_pairs": len(self.spot_pairs),
        }

    def pricing_configurations(self) -> dict[str, BinancePricingConfiguration]:
        configs = {asset.unique_identifier: asset.pricing_configuration for asset in self.currencies}
        configs.update({asset.unique_identifier: asset.pricing_configuration for asset in self.spot_pairs})
        return configs


class BinanceSpotRegistrationResolution(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    existing_currency_uids_by_unique_identifier: dict[str, uuid.UUID] = Field(default_factory=dict)
    missing_currencies: list[BinanceCurrencyAssetDefinition] = Field(default_factory=list)
    existing_spot_pair_uids_by_unique_identifier: dict[str, uuid.UUID] = Field(default_factory=dict)
    missing_spot_pairs: list[BinanceSpotPairAssetDefinition] = Field(default_factory=list)
    conflicting_assets_by_unique_identifier: dict[str, dict[str, Any]] = Field(default_factory=dict)
    existing_assets_by_unique_identifier: dict[str, Any] = Field(default_factory=dict, exclude=True)

    @property
    def has_conflicts(self) -> bool:
        return bool(self.conflicting_assets_by_unique_identifier)

    def summary(self) -> dict[str, int]:
        return {
            "existing_currency_assets": len(self.existing_currency_uids_by_unique_identifier),
            "currency_assets_to_create": len(self.missing_currencies),
            "existing_spot_pairs": len(self.existing_spot_pair_uids_by_unique_identifier),
            "spot_pairs_to_create": len(self.missing_spot_pairs),
            "conflicting_assets": len(self.conflicting_assets_by_unique_identifier),
        }


def build_currency_unique_identifier(asset_symbol: str) -> str:
    return f"{asset_symbol.upper()}{BINANCE_UID_SUFFIX}"


def build_spot_pair_unique_identifier(base_asset_symbol: str, quote_asset_symbol: str) -> str:
    return f"{base_asset_symbol.upper()}/{quote_asset_symbol.upper()}{BINANCE_UID_SUFFIX}"


def _build_currency_definition(asset_symbol: str) -> BinanceCurrencyAssetDefinition:
    unique_identifier = build_currency_unique_identifier(asset_symbol)
    pricing_configuration = BinancePricingConfiguration(
        asset_kind=BinanceAssetKind.CURRENCY,
        unique_identifier=unique_identifier,
        base_asset=unique_identifier,
        base_asset_symbol=asset_symbol.upper(),
    )
    return BinanceCurrencyAssetDefinition(
        asset_symbol=asset_symbol.upper(),
        unique_identifier=unique_identifier,
        pricing_configuration=pricing_configuration,
    )


def _build_spot_pair_definition(
    symbol: BinanceSpotSymbol,
    *,
    currency_identifier_map: dict[str, str],
) -> BinanceSpotPairAssetDefinition:
    base_symbol = symbol.base_asset.upper()
    quote_symbol = symbol.quote_asset.upper()
    unique_identifier = build_spot_pair_unique_identifier(base_symbol, quote_symbol)

    pricing_configuration = BinancePricingConfiguration(
        asset_kind=BinanceAssetKind.SPOT,
        unique_identifier=unique_identifier,
        base_asset=currency_identifier_map[base_symbol],
        quote_asset=currency_identifier_map[quote_symbol],
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        binance_symbol=symbol.symbol,
    )
    return BinanceSpotPairAssetDefinition(
        symbol=symbol.symbol,
        status=symbol.status,
        unique_identifier=unique_identifier,
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        base_asset_unique_identifier=currency_identifier_map[base_symbol],
        quote_asset_unique_identifier=currency_identifier_map[quote_symbol],
        base_asset_precision=symbol.base_asset_precision,
        quote_asset_precision=symbol.quote_asset_precision,
        is_spot_trading_allowed=symbol.is_spot_trading_allowed,
        is_margin_trading_allowed=symbol.is_margin_trading_allowed,
        pricing_configuration=pricing_configuration,
    )


def build_spot_registration_plan_for_symbols(
    spot_symbols: list[BinanceSpotSymbol],
) -> BinanceSpotRegistrationPlan:
    if not spot_symbols:
        raise ValueError("At least one Binance SPOT symbol is required to build a registration plan.")

    currency_symbols = sorted(
        {
            symbol.base_asset.upper()
            for symbol in spot_symbols
        }
        | {
            symbol.quote_asset.upper()
            for symbol in spot_symbols
        }
    )
    currencies = [_build_currency_definition(asset_symbol) for asset_symbol in currency_symbols]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }

    spot_pairs = [
        _build_spot_pair_definition(symbol, currency_identifier_map=currency_identifier_map)
        for symbol in spot_symbols
    ]
    return BinanceSpotRegistrationPlan(currencies=currencies, spot_pairs=spot_pairs)


def build_binance_spot_registration_plan(
    exchange_info: dict[str, Any] | None = None,
) -> BinanceSpotRegistrationPlan:
    exchange_info = exchange_info or fetch_binance_spot_exchange_info()
    spot_symbols = load_binance_spot_symbols(exchange_info)
    return build_spot_registration_plan_for_symbols(spot_symbols)


def build_single_spot_pair_registration_plan(
    pair: str,
    exchange_info: dict[str, Any] | None = None,
) -> BinanceSpotRegistrationPlan:
    target_symbol = find_binance_spot_symbol(pair, exchange_info=exchange_info)
    currencies = [
        _build_currency_definition(target_symbol.base_asset),
        _build_currency_definition(target_symbol.quote_asset),
    ]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }
    spot_pair = _build_spot_pair_definition(
        target_symbol,
        currency_identifier_map=currency_identifier_map,
    )
    return BinanceSpotRegistrationPlan(
        currencies=currencies,
        spot_pairs=[spot_pair],
    )


def build_top_market_cap_spot_registration_plan(
    *,
    top_n: int = 100,
    quote_asset: str = "USDT",
    exchange_info: dict[str, Any] | None = None,
    exclude_stablecoins: bool = True,
) -> BinanceSpotRegistrationPlan:
    target_quote_asset = quote_asset.upper()
    market_cap_source_limit = top_n
    if exclude_stablecoins:
        market_cap_source_limit = top_n + len(STABLE_COINS_SYMBOLS)
    market_cap_entries = extract_market_cap_symbols(top_n=market_cap_source_limit)
    market_cap_rank_by_symbol = {
        entry.symbol.upper(): entry.rank
        for entry in market_cap_entries
        if not exclude_stablecoins or entry.symbol.upper() not in STABLE_COINS_SYMBOLS
    }

    exchange_info = exchange_info or fetch_binance_spot_exchange_info()
    spot_symbols = load_binance_spot_symbols(exchange_info)
    selected_symbols = select_top_market_cap_spot_symbols(
        spot_symbols,
        quote_asset=target_quote_asset,
        market_cap_rank_by_symbol=market_cap_rank_by_symbol,
        exclude_stablecoins=exclude_stablecoins,
    )
    selected_symbols = selected_symbols[:top_n]

    if not selected_symbols:
        raise ValueError(
            f"No Binance SPOT symbols matched the top {top_n} market-cap assets with quote asset "
            f"{target_quote_asset}."
        )

    return build_spot_registration_plan_for_symbols(selected_symbols)


def _load_msm_assets_api() -> tuple[Any, Any, Any]:
    from msm.api.assets import Asset, AssetType, CurrencySpot

    return Asset, AssetType, CurrencySpot


def _load_msm_query_helpers() -> tuple[Any, Any]:
    from msm.api.base import operation_result_rows
    from msm.repositories.crud import search_model

    return operation_result_rows, search_model


def _coerce_uuid(value: Any) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def _query_existing_assets_by_unique_identifier(
    unique_identifiers: list[str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    if not unique_identifiers:
        return {}

    create_spot_markets_runtime(timeout=timeout)
    Asset, _, _ = _load_msm_assets_api()
    operation_result_rows, search_model = _load_msm_query_helpers()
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
    asset_uids: list[uuid.UUID | str],
    *,
    timeout: float | None = None,
) -> dict[uuid.UUID, Any]:
    if not asset_uids:
        return {}

    create_spot_markets_runtime(timeout=timeout)
    Asset, _, _ = _load_msm_assets_api()
    operation_result_rows, search_model = _load_msm_query_helpers()
    normalized_uids = sorted({_coerce_uuid(asset_uid) for asset_uid in asset_uids}, key=str)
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


def _query_currency_spot_details_by_asset_uid(
    asset_uids: list[uuid.UUID | str],
    *,
    timeout: float | None = None,
) -> dict[uuid.UUID, dict[str, Any]]:
    if not asset_uids:
        return {}

    create_spot_markets_runtime(timeout=timeout)
    _, _, CurrencySpot = _load_msm_assets_api()
    _, search_model = _load_msm_query_helpers()
    from msm.models import CurrencySpotAssetDetailsTable

    normalized_uids = sorted({_coerce_uuid(asset_uid) for asset_uid in asset_uids}, key=str)
    result = search_model(
        CurrencySpot._active_context(),
        model=CurrencySpotAssetDetailsTable,
        in_filters={"asset_uid": normalized_uids},
        limit=max(500, len(normalized_uids)),
    )
    operation_result_rows, _ = _load_msm_query_helpers()
    return {
        _coerce_uuid(row["asset_uid"]): row for row in operation_result_rows(result)
    }


def _query_currency_spot_details_by_relation(
    *,
    base_currency_uids: set[uuid.UUID],
    quote_currency_uids: set[uuid.UUID],
    timeout: float | None = None,
) -> list[dict[str, Any]]:
    if not base_currency_uids or not quote_currency_uids:
        return []

    create_spot_markets_runtime(timeout=timeout)
    _, _, CurrencySpot = _load_msm_assets_api()
    operation_result_rows, search_model = _load_msm_query_helpers()
    from msm.models import CurrencySpotAssetDetailsTable

    max_relation_count = max(
        500,
        len(base_currency_uids) * len(quote_currency_uids),
    )
    result = search_model(
        CurrencySpot._active_context(),
        model=CurrencySpotAssetDetailsTable,
        in_filters={
            "base_currency_uid": sorted(base_currency_uids, key=str),
            "quote_currency_uid": sorted(quote_currency_uids, key=str),
        },
        limit=max_relation_count,
    )
    return operation_result_rows(result)


def _build_currency_spot_row(
    *,
    asset: Any,
    detail_row: dict[str, Any],
) -> Any:
    _, _, CurrencySpot = _load_msm_assets_api()
    return CurrencySpot.model_validate(
        {
            **detail_row,
            "uid": detail_row["asset_uid"],
            "unique_identifier": asset.unique_identifier,
            "asset_type": asset.asset_type,
        }
    )


def _resolve_existing_spot_pairs(
    *,
    spot_pairs: list[BinanceSpotPairAssetDefinition],
    existing_currency_assets_by_unique_identifier: dict[str, Any],
    existing_pair_assets_by_unique_identifier: dict[str, Any],
    timeout: float | None = None,
) -> tuple[dict[str, Any], list[BinanceSpotPairAssetDefinition], dict[str, dict[str, Any]]]:
    if not spot_pairs:
        return {}, [], {}

    expected_existing_pair_uids: dict[str, tuple[uuid.UUID | None, uuid.UUID | None]] = {}
    relation_lookup_pairs: dict[str, tuple[uuid.UUID, uuid.UUID]] = {}
    for spot_pair in spot_pairs:
        base_currency = existing_currency_assets_by_unique_identifier.get(
            spot_pair.base_asset_unique_identifier
        )
        quote_currency = existing_currency_assets_by_unique_identifier.get(
            spot_pair.quote_asset_unique_identifier
        )
        expected_existing_pair_uids[spot_pair.unique_identifier] = (
            _coerce_uuid(base_currency.uid) if base_currency is not None else None,
            _coerce_uuid(quote_currency.uid) if quote_currency is not None else None,
        )
        if base_currency is not None and quote_currency is not None:
            relation_lookup_pairs[spot_pair.unique_identifier] = (
                _coerce_uuid(base_currency.uid),
                _coerce_uuid(quote_currency.uid),
            )

    detail_rows_by_asset_uid = _query_currency_spot_details_by_asset_uid(
        [
            asset.uid
            for asset in existing_pair_assets_by_unique_identifier.values()
        ],
        timeout=timeout,
    )
    relation_rows = (
        _query_currency_spot_details_by_relation(
            base_currency_uids={uids[0] for uids in relation_lookup_pairs.values()},
            quote_currency_uids={uids[1] for uids in relation_lookup_pairs.values()},
            timeout=timeout,
        )
        if relation_lookup_pairs
        else []
    )
    relation_rows_by_pair = {
        (_coerce_uuid(row["base_currency_uid"]), _coerce_uuid(row["quote_currency_uid"])): row
        for row in relation_rows
    }
    related_asset_uids: set[uuid.UUID] = {
        _coerce_uuid(row["asset_uid"]) for row in relation_rows
    }
    related_asset_uids.update(
        _coerce_uuid(row["base_currency_uid"]) for row in detail_rows_by_asset_uid.values()
    )
    related_asset_uids.update(
        _coerce_uuid(row["quote_currency_uid"]) for row in detail_rows_by_asset_uid.values()
    )
    related_assets_by_uid = _query_assets_by_uid(
        list(related_asset_uids),
        timeout=timeout,
    )

    existing_spot_pairs_by_unique_identifier: dict[str, Any] = {}
    missing_spot_pairs: list[BinanceSpotPairAssetDefinition] = []
    conflicts_by_unique_identifier: dict[str, dict[str, Any]] = {}

    for spot_pair in spot_pairs:
        expected_base_uid, expected_quote_uid = expected_existing_pair_uids[
            spot_pair.unique_identifier
        ]
        existing_asset = existing_pair_assets_by_unique_identifier.get(spot_pair.unique_identifier)
        if existing_asset is not None:
            detail_row = detail_rows_by_asset_uid.get(_coerce_uuid(existing_asset.uid))
            if detail_row is None:
                conflicts_by_unique_identifier[spot_pair.unique_identifier] = {
                    "reason": "existing_currency_spot_missing_detail_row",
                    "existing_asset_uid": str(existing_asset.uid),
                }
                continue

            actual_base_uid = _coerce_uuid(detail_row["base_currency_uid"])
            actual_quote_uid = _coerce_uuid(detail_row["quote_currency_uid"])
            actual_base_asset = related_assets_by_uid.get(actual_base_uid)
            actual_quote_asset = related_assets_by_uid.get(actual_quote_uid)
            if actual_base_asset is None or actual_quote_asset is None:
                conflicts_by_unique_identifier[spot_pair.unique_identifier] = {
                    "reason": "existing_currency_spot_relation_missing_currency_asset_row",
                    "existing_asset_uid": str(existing_asset.uid),
                    "actual_base_currency_uid": str(actual_base_uid),
                    "actual_quote_currency_uid": str(actual_quote_uid),
                }
                continue
            if (
                actual_base_asset.unique_identifier != spot_pair.base_asset_unique_identifier
                or actual_quote_asset.unique_identifier != spot_pair.quote_asset_unique_identifier
            ):
                conflicts_by_unique_identifier[spot_pair.unique_identifier] = {
                    "reason": "existing_currency_spot_relation_mismatch",
                    "existing_asset_uid": str(existing_asset.uid),
                    "expected_base_currency_unique_identifier": (
                        spot_pair.base_asset_unique_identifier
                    ),
                    "expected_quote_currency_unique_identifier": (
                        spot_pair.quote_asset_unique_identifier
                    ),
                    "actual_base_currency_uid": str(actual_base_uid),
                    "actual_quote_currency_uid": str(actual_quote_uid),
                    "actual_base_currency_unique_identifier": (
                        actual_base_asset.unique_identifier
                    ),
                    "actual_quote_currency_unique_identifier": (
                        actual_quote_asset.unique_identifier
                    ),
                }
                continue

            existing_spot_pairs_by_unique_identifier[spot_pair.unique_identifier] = (
                _build_currency_spot_row(asset=existing_asset, detail_row=detail_row)
            )
            continue

        if expected_base_uid is None or expected_quote_uid is None:
            missing_spot_pairs.append(spot_pair)
            continue

        relation_row = relation_rows_by_pair.get((expected_base_uid, expected_quote_uid))
        if relation_row is not None:
            related_asset = related_assets_by_uid.get(_coerce_uuid(relation_row["asset_uid"]))
            if related_asset is None:
                conflicts_by_unique_identifier[spot_pair.unique_identifier] = {
                    "reason": "existing_currency_spot_relation_missing_asset_row",
                    "relation_asset_uid": str(relation_row["asset_uid"]),
                    "base_currency_uid": str(expected_base_uid),
                    "quote_currency_uid": str(expected_quote_uid),
                }
                continue
            if related_asset.unique_identifier != spot_pair.unique_identifier:
                conflicts_by_unique_identifier[spot_pair.unique_identifier] = {
                    "reason": "equivalent_currency_spot_exists_with_different_unique_identifier",
                    "expected_base_currency_uid": str(expected_base_uid),
                    "expected_quote_currency_uid": str(expected_quote_uid),
                    "existing_asset_uid": str(related_asset.uid),
                    "existing_unique_identifier": related_asset.unique_identifier,
                }
                continue

        missing_spot_pairs.append(spot_pair)

    return (
        existing_spot_pairs_by_unique_identifier,
        missing_spot_pairs,
        conflicts_by_unique_identifier,
    )


def resolve_binance_spot_registration_plan(
    plan: BinanceSpotRegistrationPlan,
    *,
    timeout: float | None = None,
) -> BinanceSpotRegistrationResolution:
    existing_assets_by_uid = _query_existing_assets_by_unique_identifier(
        [asset.unique_identifier for asset in plan.currencies]
        + [asset.unique_identifier for asset in plan.spot_pairs],
        timeout=timeout,
    )

    existing_currency_uids_by_uid: dict[str, uuid.UUID] = {}
    missing_currencies: list[BinanceCurrencyAssetDefinition] = []
    conflicts_by_unique_identifier: dict[str, dict[str, Any]] = {}
    for currency in plan.currencies:
        existing_asset = existing_assets_by_uid.get(currency.unique_identifier)
        if existing_asset is None:
            missing_currencies.append(currency)
            continue
        if existing_asset.asset_type != MSM_CURRENCY_ASSET_TYPE:
            conflicts_by_unique_identifier[currency.unique_identifier] = {
                "reason": "existing_asset_has_wrong_asset_type",
                "expected_asset_type": MSM_CURRENCY_ASSET_TYPE,
                "existing_asset_uid": str(existing_asset.uid),
                "existing_asset_type": existing_asset.asset_type,
            }
            continue
        existing_currency_uids_by_uid[currency.unique_identifier] = _coerce_uuid(
            existing_asset.uid
        )

    existing_pair_assets_by_unique_identifier: dict[str, Any] = {}
    for spot_pair in plan.spot_pairs:
        existing_asset = existing_assets_by_uid.get(spot_pair.unique_identifier)
        if existing_asset is None:
            continue
        if existing_asset.asset_type != MSM_CURRENCY_SPOT_ASSET_TYPE:
            conflicts_by_unique_identifier[spot_pair.unique_identifier] = {
                "reason": "existing_asset_has_wrong_asset_type",
                "expected_asset_type": MSM_CURRENCY_SPOT_ASSET_TYPE,
                "existing_asset_uid": str(existing_asset.uid),
                "existing_asset_type": existing_asset.asset_type,
            }
            continue
        existing_pair_assets_by_unique_identifier[spot_pair.unique_identifier] = existing_asset

    existing_spot_pairs_by_unique_identifier, missing_spot_pairs, pair_conflicts = (
        _resolve_existing_spot_pairs(
            spot_pairs=plan.spot_pairs,
            existing_currency_assets_by_unique_identifier={
                unique_identifier: existing_assets_by_uid[unique_identifier]
                for unique_identifier in existing_currency_uids_by_uid
            },
            existing_pair_assets_by_unique_identifier=existing_pair_assets_by_unique_identifier,
            timeout=timeout,
        )
    )
    conflicts_by_unique_identifier.update(pair_conflicts)

    return BinanceSpotRegistrationResolution(
        existing_currency_uids_by_unique_identifier=existing_currency_uids_by_uid,
        missing_currencies=missing_currencies,
        existing_spot_pair_uids_by_unique_identifier={
            unique_identifier: _coerce_uuid(asset.uid)
            for unique_identifier, asset in existing_spot_pairs_by_unique_identifier.items()
        },
        missing_spot_pairs=missing_spot_pairs,
        conflicting_assets_by_unique_identifier=conflicts_by_unique_identifier,
        existing_assets_by_unique_identifier=existing_assets_by_uid,
    )


def apply_binance_pricing_configurations(
    *,
    assets_by_unique_identifier: dict[str, Any],
    plan: BinanceSpotRegistrationPlan,
    pricing_details_date: dt.datetime | None = None,
    timeout: float | None = None,
) -> None:
    pricing_configurations = plan.pricing_configurations()
    for unique_identifier, asset in assets_by_unique_identifier.items():
        asset_id = getattr(asset, "id", None)
        if not isinstance(asset_id, int):
            raise NotImplementedError(
                "Spot pricing-details attachment still depends on legacy Main Sequence asset ids. "
                f"Asset {unique_identifier!r} does not expose a compatible integer id."
            )
        pricing_configuration = pricing_configurations[unique_identifier]
        asset.add_instrument_pricing_details(
            pricing_configuration.to_backend_payload(
                asset_id=asset_id,
                pricing_details_date=pricing_details_date,
            ),
            timeout=timeout,
        )


def register_binance_spot_assets(
    plan: BinanceSpotRegistrationPlan | None = None,
    *,
    timeout: float | None = None,
    attach_pricing_details: bool = False,
    pricing_details_date: dt.datetime | None = None,
    registration_resolution: BinanceSpotRegistrationResolution | None = None,
) -> dict[str, dict[str, Any]]:
    plan = plan or build_binance_spot_registration_plan()
    registration_resolution = registration_resolution or resolve_binance_spot_registration_plan(
        plan,
        timeout=timeout,
    )
    if registration_resolution.has_conflicts:
        raise RuntimeError(
            "Conflicting existing ms-markets spot assets were found for the planned registration:\n"
            + json.dumps(
                registration_resolution.conflicting_assets_by_unique_identifier,
                indent=2,
                sort_keys=True,
            )
        )
    if attach_pricing_details:
        raise NotImplementedError(
            "Spot pricing-details attachment still depends on the legacy custom-asset metadata path. "
            "Complete the ADR 0001 compatibility bridge before using --attach-pricing-details "
            "on the migrated spot path."
        )

    existing_currencies_by_uid = {
        unique_identifier: registration_resolution.existing_assets_by_unique_identifier[unique_identifier]
        for unique_identifier in registration_resolution.existing_currency_uids_by_unique_identifier
    }
    existing_spot_pairs_by_uid = {
        unique_identifier: registration_resolution.existing_assets_by_unique_identifier[unique_identifier]
        for unique_identifier in registration_resolution.existing_spot_pair_uids_by_unique_identifier
    }

    spot_runtime = create_spot_markets_runtime(timeout=timeout)
    currency_registration = ensure_msm_assets(
        [
            MsmAssetRegistrationDefinition(
                unique_identifier=currency.unique_identifier,
                asset_type=MSM_CURRENCY_ASSET_TYPE,
                snapshot={
                    "symbol": currency.asset_symbol,
                    "exchange_code": BINANCE_EXCHANGE_CODE,
                    "asset_ticker_group_id": currency.asset_symbol[:12],
                },
            )
            for currency in plan.currencies
        ],
        asset_types=[
            MsmAssetTypeDefinition(
                asset_type=MSM_CURRENCY_ASSET_TYPE,
                display_name="Currency",
                description="Currency asset.",
            )
        ],
        existing_assets_by_unique_identifier=existing_currencies_by_uid,
        time_index=plan.generated_at,
    )
    created_currencies_by_uid = currency_registration.created_assets_by_unique_identifier
    currencies_by_uid = currency_registration.assets_by_unique_identifier

    spot_pair_registration = ensure_msm_currency_spot_assets(
        [
            MsmCurrencySpotRegistrationDefinition(
                unique_identifier=spot_pair.unique_identifier,
                base_currency_unique_identifier=spot_pair.base_asset_unique_identifier,
                quote_currency_unique_identifier=spot_pair.quote_asset_unique_identifier,
                snapshot={
                    "symbol": spot_pair.symbol,
                    "exchange_code": BINANCE_EXCHANGE_CODE,
                    "asset_ticker_group_id": spot_pair.base_asset_symbol[:12],
                },
            )
            for spot_pair in plan.spot_pairs
        ],
        currency_assets_by_unique_identifier=currencies_by_uid,
        existing_assets_by_unique_identifier=existing_spot_pairs_by_uid,
        time_index=plan.generated_at,
    )
    created_spot_pairs_by_uid = spot_pair_registration.created_assets_by_unique_identifier
    spot_pairs_by_uid = spot_pair_registration.assets_by_unique_identifier
    written_characteristics = write_binance_spot_asset_characteristics(
        plan=plan,
        currencies_by_unique_identifier=currencies_by_uid,
        spot_pairs_by_unique_identifier=spot_pairs_by_uid,
        spot_runtime=spot_runtime,
        source_retrieved_at=plan.generated_at,
        timeout=timeout,
    )
    if isinstance(written_characteristics, dict):
        for unique_identifier, asset in {
            **currencies_by_uid,
            **spot_pairs_by_uid,
        }.items():
            characteristics = written_characteristics.get(unique_identifier)
            if characteristics is not None:
                attach_current_snapshot_from_binance_characteristics(
                    asset,
                    characteristics,
                )

    return {
        "currencies": currencies_by_uid,
        "spot_pairs": spot_pairs_by_uid,
        "existing_currencies": existing_currencies_by_uid,
        "created_currencies": created_currencies_by_uid,
        "existing_spot_pairs": existing_spot_pairs_by_uid,
        "created_spot_pairs": created_spot_pairs_by_uid,
    }
