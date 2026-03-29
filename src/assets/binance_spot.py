from __future__ import annotations

import datetime as dt
import json
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import QuantLib as ql
from pydantic import BaseModel, ConfigDict, Field

from ..extractors.market_cap import extract_market_cap_symbols
from ..http_utils import fetch_json
from ..settings import (
    BINANCE_EXCHANGE_CODE,
    BINANCE_MARKET_TYPE,
    BINANCE_SPOT_EXCHANGE_INFO_URL,
    BINANCE_UID_SUFFIX,
    BINANCE_VENUE,
    DEFAULT_CRYPTO_MARKET_SECTOR,
    DEFAULT_CRYPTO_SECURITY_TYPE,
    DEFAULT_CRYPTO_SECURITY_TYPE_2,
    SPOT_QUANTLIB_CURRENCY_ALIASES,
)

if TYPE_CHECKING:
    import mainsequence.client as msc


class BinanceAssetKind(StrEnum):
    CURRENCY = "currency"
    SPOT = "spot"


class QuantLibCurrencyDescriptor(BaseModel):
    requested_code: str
    resolved_code: str
    quantlib_class_name: str
    code: str
    name: str
    symbol: str
    numeric_code: int
    fractions_per_unit: int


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
    quantlib_base_currency: QuantLibCurrencyDescriptor | None = None
    quantlib_quote_currency: QuantLibCurrencyDescriptor | None = None
    quantlib_exchange_rate_supported: bool = False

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
            "quantlib": {
                "base_currency": (
                    self.quantlib_base_currency.model_dump(mode="json")
                    if self.quantlib_base_currency
                    else None
                ),
                "quote_currency": (
                    self.quantlib_quote_currency.model_dump(mode="json")
                    if self.quantlib_quote_currency
                    else None
                ),
                "exchange_rate_supported": self.quantlib_exchange_rate_supported,
                "exchange_rate_pair": (
                    {
                        "source_currency": self.quantlib_base_currency.resolved_code,
                        "target_currency": self.quantlib_quote_currency.resolved_code,
                        "type": "QuantLib.ExchangeRate",
                    }
                    if self.quantlib_base_currency and self.quantlib_quote_currency
                    else None
                ),
            },
        }
        if asset_id is not None:
            instrument_payload["main_sequence_asset_id"] = asset_id

        return {
            "instrument": instrument_payload,
            "pricing_details_date": as_of.timestamp(),
        }


class BinanceSpotSymbol(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    symbol: str
    status: str
    base_asset: str = Field(alias="baseAsset")
    quote_asset: str = Field(alias="quoteAsset")
    base_asset_precision: int = Field(alias="baseAssetPrecision")
    quote_asset_precision: int = Field(alias="quoteAssetPrecision")
    is_spot_trading_allowed: bool = Field(alias="isSpotTradingAllowed")
    is_margin_trading_allowed: bool = Field(alias="isMarginTradingAllowed")
    permissions: list[str] = Field(default_factory=list)
    permission_sets: list[list[str]] = Field(default_factory=list, alias="permissionSets")

    @property
    def display_symbol(self) -> str:
        return f"{self.base_asset}/{self.quote_asset}"

    @property
    def has_spot_permission(self) -> bool:
        if "SPOT" in self.permissions:
            return True
        return any("SPOT" in permission_set for permission_set in self.permission_sets)


class BinanceCurrencyAssetDefinition(BaseModel):
    asset_symbol: str
    unique_identifier: str
    pricing_configuration: BinancePricingConfiguration
    quantlib_currency: QuantLibCurrencyDescriptor | None = None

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

    existing_currency_ids_by_unique_identifier: dict[str, int | None] = Field(default_factory=dict)
    missing_currencies: list[BinanceCurrencyAssetDefinition] = Field(default_factory=list)
    existing_spot_pair_ids_by_unique_identifier: dict[str, int | None] = Field(default_factory=dict)
    missing_spot_pairs: list[BinanceSpotPairAssetDefinition] = Field(default_factory=list)
    existing_assets_by_unique_identifier: dict[str, Any] = Field(default_factory=dict, exclude=True)

    def summary(self) -> dict[str, int]:
        return {
            "existing_currency_assets": len(self.existing_currency_ids_by_unique_identifier),
            "currency_assets_to_create": len(self.missing_currencies),
            "existing_spot_pairs": len(self.existing_spot_pair_ids_by_unique_identifier),
            "spot_pairs_to_create": len(self.missing_spot_pairs),
        }


def _normalize_pair_selector(pair: str) -> tuple[str, str]:
    normalized_pair = pair.strip().upper()
    normalized_binance_symbol = normalized_pair.replace("/", "")
    return normalized_pair, normalized_binance_symbol


def build_currency_unique_identifier(asset_symbol: str) -> str:
    return f"{asset_symbol.upper()}{BINANCE_UID_SUFFIX}"


def build_spot_pair_unique_identifier(base_asset_symbol: str, quote_asset_symbol: str) -> str:
    return f"{base_asset_symbol.upper()}/{quote_asset_symbol.upper()}{BINANCE_UID_SUFFIX}"


def fetch_binance_spot_exchange_info(url: str = BINANCE_SPOT_EXCHANGE_INFO_URL) -> dict[str, Any]:
    return fetch_json(url, source_name="Binance exchangeInfo")


def _resolve_quantlib_currency(asset_symbol: str) -> QuantLibCurrencyDescriptor | None:
    requested_code = asset_symbol.upper()
    resolved_code = SPOT_QUANTLIB_CURRENCY_ALIASES.get(requested_code, requested_code)
    class_name = f"{resolved_code}Currency"
    currency_constructor = getattr(ql, class_name, None)
    if currency_constructor is None:
        return None

    currency = currency_constructor()
    return QuantLibCurrencyDescriptor(
        requested_code=requested_code,
        resolved_code=resolved_code,
        quantlib_class_name=class_name,
        code=currency.code(),
        name=currency.name(),
        symbol=currency.symbol(),
        numeric_code=currency.numericCode(),
        fractions_per_unit=currency.fractionsPerUnit(),
    )


def _build_currency_definition(asset_symbol: str) -> BinanceCurrencyAssetDefinition:
    unique_identifier = build_currency_unique_identifier(asset_symbol)
    quantlib_currency = _resolve_quantlib_currency(asset_symbol)
    pricing_configuration = BinancePricingConfiguration(
        asset_kind=BinanceAssetKind.CURRENCY,
        unique_identifier=unique_identifier,
        base_asset=unique_identifier,
        base_asset_symbol=asset_symbol.upper(),
        quantlib_base_currency=quantlib_currency,
        quantlib_exchange_rate_supported=quantlib_currency is not None,
    )
    return BinanceCurrencyAssetDefinition(
        asset_symbol=asset_symbol.upper(),
        unique_identifier=unique_identifier,
        pricing_configuration=pricing_configuration,
        quantlib_currency=quantlib_currency,
    )


def _build_spot_pair_definition(
    symbol: BinanceSpotSymbol,
    *,
    currency_identifier_map: dict[str, str],
) -> BinanceSpotPairAssetDefinition:
    base_symbol = symbol.base_asset.upper()
    quote_symbol = symbol.quote_asset.upper()
    unique_identifier = build_spot_pair_unique_identifier(base_symbol, quote_symbol)

    quantlib_base_currency = _resolve_quantlib_currency(base_symbol)
    quantlib_quote_currency = _resolve_quantlib_currency(quote_symbol)
    pricing_configuration = BinancePricingConfiguration(
        asset_kind=BinanceAssetKind.SPOT,
        unique_identifier=unique_identifier,
        base_asset=currency_identifier_map[base_symbol],
        quote_asset=currency_identifier_map[quote_symbol],
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        binance_symbol=symbol.symbol,
        quantlib_base_currency=quantlib_base_currency,
        quantlib_quote_currency=quantlib_quote_currency,
        quantlib_exchange_rate_supported=(
            quantlib_base_currency is not None and quantlib_quote_currency is not None
        ),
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


def load_binance_spot_symbols(exchange_info: dict[str, Any]) -> list[BinanceSpotSymbol]:
    spot_symbols: list[BinanceSpotSymbol] = []
    for raw_symbol in exchange_info.get("symbols", []):
        symbol = BinanceSpotSymbol.model_validate(raw_symbol)
        if symbol.has_spot_permission:
            spot_symbols.append(symbol)
    return sorted(spot_symbols, key=lambda item: item.symbol)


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
    exchange_info = exchange_info or fetch_binance_spot_exchange_info()
    normalized_pair, normalized_binance_symbol = _normalize_pair_selector(pair)
    spot_symbols = load_binance_spot_symbols(exchange_info)

    matching_symbols = [
        symbol
        for symbol in spot_symbols
        if symbol.display_symbol.upper() == normalized_pair or symbol.symbol.upper() == normalized_binance_symbol
    ]
    if not matching_symbols:
        raise ValueError(f"Binance SPOT pair {pair!r} was not found in exchangeInfo.")
    if len(matching_symbols) > 1:
        raise ValueError(
            f"Binance SPOT pair selector {pair!r} matched multiple symbols: "
            f"{[symbol.symbol for symbol in matching_symbols]!r}."
        )

    target_symbol = matching_symbols[0]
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
) -> BinanceSpotRegistrationPlan:
    target_quote_asset = quote_asset.upper()
    market_cap_entries = extract_market_cap_symbols(top_n=top_n)
    market_cap_rank_by_symbol = {
        entry.symbol.upper(): entry.rank for entry in market_cap_entries
    }

    exchange_info = exchange_info or fetch_binance_spot_exchange_info()
    spot_symbols = load_binance_spot_symbols(exchange_info)
    selected_symbols = [
        symbol
        for symbol in spot_symbols
        if symbol.quote_asset.upper() == target_quote_asset
        and symbol.base_asset.upper() in market_cap_rank_by_symbol
    ]
    selected_symbols.sort(key=lambda symbol: market_cap_rank_by_symbol[symbol.base_asset.upper()])

    if not selected_symbols:
        raise ValueError(
            f"No Binance SPOT symbols matched the top {top_n} market-cap assets with quote asset "
            f"{target_quote_asset}."
        )

    return build_spot_registration_plan_for_symbols(selected_symbols)


def _load_mainsequence_client() -> Any:
    import mainsequence.client as msc

    return msc


def _query_existing_assets_by_unique_identifier(
    unique_identifiers: list[str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    if not unique_identifiers:
        return {}

    msc = _load_mainsequence_client()
    query_identifiers = sorted(set(unique_identifiers))
    existing_assets = msc.Asset.query(
        unique_identifier__in=query_identifiers,
        per_page=min(500, len(query_identifiers)),
        timeout=timeout,
    )
    return {asset.unique_identifier: asset for asset in existing_assets}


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

    existing_currency_ids_by_uid: dict[str, int | None] = {}
    missing_currencies: list[BinanceCurrencyAssetDefinition] = []
    for currency in plan.currencies:
        existing_asset = existing_assets_by_uid.get(currency.unique_identifier)
        if existing_asset is None:
            missing_currencies.append(currency)
            continue
        existing_currency_ids_by_uid[currency.unique_identifier] = existing_asset.id

    existing_spot_pair_ids_by_uid: dict[str, int | None] = {}
    missing_spot_pairs: list[BinanceSpotPairAssetDefinition] = []
    for spot_pair in plan.spot_pairs:
        existing_asset = existing_assets_by_uid.get(spot_pair.unique_identifier)
        if existing_asset is None:
            missing_spot_pairs.append(spot_pair)
            continue
        existing_spot_pair_ids_by_uid[spot_pair.unique_identifier] = existing_asset.id

    return BinanceSpotRegistrationResolution(
        existing_currency_ids_by_unique_identifier=existing_currency_ids_by_uid,
        missing_currencies=missing_currencies,
        existing_spot_pair_ids_by_unique_identifier=existing_spot_pair_ids_by_uid,
        missing_spot_pairs=missing_spot_pairs,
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
        pricing_configuration = pricing_configurations[unique_identifier]
        asset.add_instrument_pricing_details(
            pricing_configuration.to_backend_payload(
                asset_id=asset.id,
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
    msc = _load_mainsequence_client()
    plan = plan or build_binance_spot_registration_plan()
    registration_resolution = registration_resolution or resolve_binance_spot_registration_plan(
        plan,
        timeout=timeout,
    )

    existing_currencies_by_uid = {
        unique_identifier: registration_resolution.existing_assets_by_unique_identifier[unique_identifier]
        for unique_identifier in registration_resolution.existing_currency_ids_by_unique_identifier
    }
    existing_spot_pairs_by_uid = {
        unique_identifier: registration_resolution.existing_assets_by_unique_identifier[unique_identifier]
        for unique_identifier in registration_resolution.existing_spot_pair_ids_by_unique_identifier
    }

    created_currency_assets = (
        msc.Asset.batch_get_or_register_custom_assets(
            [asset.to_mainsequence_payload() for asset in registration_resolution.missing_currencies],
            timeout=timeout,
        )
        if registration_resolution.missing_currencies
        else []
    )
    created_currencies_by_uid = {
        asset.unique_identifier: asset for asset in created_currency_assets
    }

    created_spot_pair_assets = (
        msc.Asset.batch_get_or_register_custom_assets(
            [asset.to_mainsequence_payload() for asset in registration_resolution.missing_spot_pairs],
            timeout=timeout,
        )
        if registration_resolution.missing_spot_pairs
        else []
    )
    created_spot_pairs_by_uid = {
        asset.unique_identifier: asset for asset in created_spot_pair_assets
    }

    currencies_by_uid = {
        **existing_currencies_by_uid,
        **created_currencies_by_uid,
    }
    spot_pairs_by_uid = {
        **existing_spot_pairs_by_uid,
        **created_spot_pairs_by_uid,
    }

    if attach_pricing_details:
        assets_by_uid = {
            **currencies_by_uid,
            **spot_pairs_by_uid,
        }
        apply_binance_pricing_configurations(
            assets_by_unique_identifier=assets_by_uid,
            plan=plan,
            pricing_details_date=pricing_details_date,
            timeout=timeout,
        )

    return {
        "currencies": currencies_by_uid,
        "spot_pairs": spot_pairs_by_uid,
        "existing_currencies": existing_currencies_by_uid,
        "created_currencies": created_currencies_by_uid,
        "existing_spot_pairs": existing_spot_pairs_by_uid,
        "created_spot_pairs": created_spot_pairs_by_uid,
    }
