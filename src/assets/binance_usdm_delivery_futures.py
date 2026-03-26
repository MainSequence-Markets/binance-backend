from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .binance_usdm_futures import (
    BINANCE_FUTURES_MARKET_TYPE,
    BINANCE_FUTURES_TYPE,
    BINANCE_FUTURES_VENUE,
    BinanceUsdmCurrencyAssetDefinition,
    QuantLibCurrencyDescriptor,
    _build_currency_definition,
    _load_mainsequence_client,
    _load_markets_constants,
    _resolve_quantlib_currency,
    _spot_pair_lookup,
    _timestamp_ms_to_utc,
    build_futures_currency_unique_identifier,
    fetch_binance_usdm_futures_exchange_info,
    load_binance_usdm_asset_info,
)
from .binance_spot import fetch_binance_spot_exchange_info


USDM_DELIVERY_CONTRACT_TYPES = {"CURRENT_QUARTER", "NEXT_QUARTER"}


class BinanceUsdmDeliveryAssetKind(StrEnum):
    CURRENCY = "currency"
    USDM_DELIVERY_FUTURE = "usdm_delivery_future"


class BinanceUsdmDeliveryPricingConfiguration(BaseModel):
    asset_kind: BinanceUsdmDeliveryAssetKind
    venue: str = BINANCE_FUTURES_VENUE
    market_type: str = BINANCE_FUTURES_MARKET_TYPE
    futures_type: str = BINANCE_FUTURES_TYPE
    unique_identifier: str
    base_asset: str
    quote_asset: str
    margin_asset: str
    base_asset_symbol: str
    quote_asset_symbol: str
    margin_asset_symbol: str
    binance_symbol: str
    contract_type: str
    maturity_code: str
    delivery_date: dt.datetime
    onboard_date: dt.datetime
    spot_reference_unique_identifier: str | None = None
    quantlib_base_currency: QuantLibCurrencyDescriptor | None = None
    quantlib_quote_currency: QuantLibCurrencyDescriptor | None = None
    quantlib_margin_currency: QuantLibCurrencyDescriptor | None = None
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
            "instrument_type": "binance_usdm_delivery_future_asset",
            "asset_kind": self.asset_kind.value,
            "venue": self.venue,
            "market_type": self.market_type,
            "futures_type": self.futures_type,
            "unique_identifier": self.unique_identifier,
            "base_asset": self.base_asset,
            "quote_asset": self.quote_asset,
            "margin_asset": self.margin_asset,
            "base_asset_symbol": self.base_asset_symbol,
            "quote_asset_symbol": self.quote_asset_symbol,
            "margin_asset_symbol": self.margin_asset_symbol,
            "binance_symbol": self.binance_symbol,
            "contract_type": self.contract_type,
            "maturity_code": self.maturity_code,
            "delivery_date": self.delivery_date.isoformat(),
            "onboard_date": self.onboard_date.isoformat(),
            "spot_reference_unique_identifier": self.spot_reference_unique_identifier,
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
                "margin_currency": (
                    self.quantlib_margin_currency.model_dump(mode="json")
                    if self.quantlib_margin_currency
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


class BinanceUsdmDeliverySymbol(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    symbol: str
    pair: str
    status: str
    contract_type: str = Field(alias="contractType")
    base_asset: str = Field(alias="baseAsset")
    quote_asset: str = Field(alias="quoteAsset")
    margin_asset: str = Field(alias="marginAsset")
    delivery_date_ms: int = Field(alias="deliveryDate")
    onboard_date_ms: int = Field(alias="onboardDate")
    underlying_type: str | None = Field(default=None, alias="underlyingType")
    underlying_sub_type: list[str] = Field(
        default_factory=list,
        alias="underlyingSubType",
    )

    @property
    def maturity_code(self) -> str:
        return self.symbol.rsplit("_", maxsplit=1)[-1]

    @property
    def display_symbol(self) -> str:
        return f"{self.base_asset}/{self.quote_asset}"

    @property
    def display_contract(self) -> str:
        return f"{self.display_symbol}_{self.maturity_code}"

    @property
    def delivery_date(self) -> dt.datetime:
        timestamp = _timestamp_ms_to_utc(self.delivery_date_ms)
        if timestamp is None:
            raise ValueError(f"Delivery date missing for {self.symbol}")
        return timestamp

    @property
    def onboard_date(self) -> dt.datetime:
        timestamp = _timestamp_ms_to_utc(self.onboard_date_ms)
        if timestamp is None:
            raise ValueError(f"Onboard date missing for {self.symbol}")
        return timestamp


class BinanceUsdmDeliveryFutureAssetDefinition(BaseModel):
    symbol: str
    pair: str
    status: str
    unique_identifier: str
    base_asset_symbol: str
    quote_asset_symbol: str
    margin_asset_symbol: str
    base_asset_unique_identifier: str
    quote_asset_unique_identifier: str
    margin_asset_unique_identifier: str
    contract_type: str
    maturity_code: str
    delivery_date: dt.datetime
    onboard_date: dt.datetime
    underlying_type: str | None = None
    underlying_sub_type: list[str] = Field(default_factory=list)
    spot_reference_unique_identifier: str | None = None
    pricing_configuration: BinanceUsdmDeliveryPricingConfiguration

    def to_mainsequence_payload(self) -> dict[str, Any]:
        constants = _load_markets_constants()
        ticker = f"{self.base_asset_symbol}/{self.quote_asset_symbol}"
        return {
            "unique_identifier": self.unique_identifier,
            "is_tradable": self.status == "TRADING",
            "security_type": constants.FIGI_SECURITY_TYPE_GENERIC_CURRENCY_FUTURE,
            "security_type_2": self.contract_type,
            "security_market_sector": constants.FIGI_MARKET_SECTOR_CURNCY,
            "snapshot": {
                "name": f"{ticker} {self.delivery_date:%Y-%m-%d}",
                "ticker": ticker,
                "exchange_code": constants.BINANCE_FUTURES_EV_SYMBOL,
                "asset_ticker_group_id": self.base_asset_symbol[:12],
                "venue_specific_properties": {
                    "venue": BINANCE_FUTURES_VENUE,
                    "market_type": BINANCE_FUTURES_MARKET_TYPE,
                    "futures_type": BINANCE_FUTURES_TYPE,
                    "asset_kind": BinanceUsdmDeliveryAssetKind.USDM_DELIVERY_FUTURE.value,
                    "binance_symbol": self.symbol,
                    "pair": self.pair,
                    "status": self.status,
                    "contract_type": self.contract_type,
                    "maturity_code": self.maturity_code,
                    "base_asset": self.base_asset_unique_identifier,
                    "quote_asset": self.quote_asset_unique_identifier,
                    "margin_asset": self.margin_asset_unique_identifier,
                    "underlying_type": self.underlying_type,
                    "underlying_sub_type": self.underlying_sub_type,
                    "delivery_date": self.delivery_date.isoformat(),
                    "onboard_date": self.onboard_date.isoformat(),
                    "spot_reference_unique_identifier": self.spot_reference_unique_identifier,
                    "pricing_configuration": self.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                },
            },
        }


class BinanceUsdmDeliveryRegistrationPlan(BaseModel):
    generated_at: dt.datetime = Field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc),
    )
    futures_type: str = BINANCE_FUTURES_TYPE
    currencies: list[BinanceUsdmCurrencyAssetDefinition]
    delivery_futures: list[BinanceUsdmDeliveryFutureAssetDefinition]

    def summary(self) -> dict[str, int]:
        return {
            "currency_assets": len(self.currencies),
            "usdm_delivery_futures": len(self.delivery_futures),
        }

    def pricing_configurations(self) -> dict[str, Any]:
        configs = {asset.unique_identifier: asset.pricing_configuration for asset in self.currencies}
        configs.update(
            {asset.unique_identifier: asset.pricing_configuration for asset in self.delivery_futures}
        )
        return configs


def build_usdm_delivery_future_unique_identifier(
    base_asset_symbol: str,
    quote_asset_symbol: str,
    maturity_code: str,
) -> str:
    return (
        f"{base_asset_symbol.upper()}/{quote_asset_symbol.upper()}_{maturity_code.upper()}"
        f"__BINANCE_FUTURES"
    )


def load_binance_usdm_delivery_symbols(
    exchange_info: dict[str, Any],
) -> list[BinanceUsdmDeliverySymbol]:
    delivery_symbols: list[BinanceUsdmDeliverySymbol] = []
    for raw_symbol in exchange_info.get("symbols", []):
        symbol = BinanceUsdmDeliverySymbol.model_validate(raw_symbol)
        if symbol.contract_type in USDM_DELIVERY_CONTRACT_TYPES and symbol.status == "TRADING":
            delivery_symbols.append(symbol)
    return sorted(delivery_symbols, key=lambda item: item.symbol)


def _build_delivery_future_definition(
    symbol: BinanceUsdmDeliverySymbol,
    *,
    currency_identifier_map: dict[str, str],
    spot_pairs_by_symbol: dict[str, str],
) -> BinanceUsdmDeliveryFutureAssetDefinition:
    base_symbol = symbol.base_asset.upper()
    quote_symbol = symbol.quote_asset.upper()
    margin_symbol = symbol.margin_asset.upper()
    unique_identifier = build_usdm_delivery_future_unique_identifier(
        base_symbol,
        quote_symbol,
        symbol.maturity_code,
    )

    quantlib_base_currency = _resolve_quantlib_currency(base_symbol)
    quantlib_quote_currency = _resolve_quantlib_currency(quote_symbol)
    quantlib_margin_currency = _resolve_quantlib_currency(margin_symbol)
    spot_reference_unique_identifier = spot_pairs_by_symbol.get(symbol.pair.upper())

    pricing_configuration = BinanceUsdmDeliveryPricingConfiguration(
        asset_kind=BinanceUsdmDeliveryAssetKind.USDM_DELIVERY_FUTURE,
        unique_identifier=unique_identifier,
        base_asset=currency_identifier_map[base_symbol],
        quote_asset=currency_identifier_map[quote_symbol],
        margin_asset=currency_identifier_map[margin_symbol],
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        margin_asset_symbol=margin_symbol,
        binance_symbol=symbol.symbol,
        contract_type=symbol.contract_type,
        maturity_code=symbol.maturity_code,
        delivery_date=symbol.delivery_date,
        onboard_date=symbol.onboard_date,
        spot_reference_unique_identifier=spot_reference_unique_identifier,
        quantlib_base_currency=quantlib_base_currency,
        quantlib_quote_currency=quantlib_quote_currency,
        quantlib_margin_currency=quantlib_margin_currency,
        quantlib_exchange_rate_supported=(
            quantlib_base_currency is not None and quantlib_quote_currency is not None
        ),
    )
    return BinanceUsdmDeliveryFutureAssetDefinition(
        symbol=symbol.symbol,
        pair=symbol.pair,
        status=symbol.status,
        unique_identifier=unique_identifier,
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        margin_asset_symbol=margin_symbol,
        base_asset_unique_identifier=currency_identifier_map[base_symbol],
        quote_asset_unique_identifier=currency_identifier_map[quote_symbol],
        margin_asset_unique_identifier=currency_identifier_map[margin_symbol],
        contract_type=symbol.contract_type,
        maturity_code=symbol.maturity_code,
        delivery_date=symbol.delivery_date,
        onboard_date=symbol.onboard_date,
        underlying_type=symbol.underlying_type,
        underlying_sub_type=symbol.underlying_sub_type,
        spot_reference_unique_identifier=spot_reference_unique_identifier,
        pricing_configuration=pricing_configuration,
    )


def build_binance_usdm_delivery_registration_plan(
    futures_exchange_info: dict[str, Any] | None = None,
    *,
    spot_exchange_info: dict[str, Any] | None = None,
) -> BinanceUsdmDeliveryRegistrationPlan:
    futures_exchange_info = futures_exchange_info or fetch_binance_usdm_futures_exchange_info()
    if spot_exchange_info is None:
        spot_exchange_info = fetch_binance_spot_exchange_info()

    delivery_symbols = load_binance_usdm_delivery_symbols(futures_exchange_info)
    asset_info_by_symbol = load_binance_usdm_asset_info(futures_exchange_info)

    currency_symbols = sorted(
        set(asset_info_by_symbol)
        | {symbol.base_asset.upper() for symbol in delivery_symbols}
        | {symbol.quote_asset.upper() for symbol in delivery_symbols}
        | {symbol.margin_asset.upper() for symbol in delivery_symbols}
    )
    currencies = [
        _build_currency_definition(
            asset_symbol,
            asset_info_by_symbol=asset_info_by_symbol,
        )
        for asset_symbol in currency_symbols
    ]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }
    spot_pairs_by_symbol = _spot_pair_lookup(spot_exchange_info)

    delivery_futures = [
        _build_delivery_future_definition(
            symbol,
            currency_identifier_map=currency_identifier_map,
            spot_pairs_by_symbol=spot_pairs_by_symbol,
        )
        for symbol in delivery_symbols
    ]
    return BinanceUsdmDeliveryRegistrationPlan(
        currencies=currencies,
        delivery_futures=delivery_futures,
    )


def build_single_usdm_delivery_registration_plan(
    contract: str,
    futures_exchange_info: dict[str, Any] | None = None,
    *,
    spot_exchange_info: dict[str, Any] | None = None,
) -> BinanceUsdmDeliveryRegistrationPlan:
    futures_exchange_info = futures_exchange_info or fetch_binance_usdm_futures_exchange_info()
    if spot_exchange_info is None:
        spot_exchange_info = fetch_binance_spot_exchange_info()

    selector = contract.strip().upper()
    delivery_symbols = load_binance_usdm_delivery_symbols(futures_exchange_info)
    matching_symbols = [
        symbol
        for symbol in delivery_symbols
        if symbol.symbol.upper() == selector or symbol.display_contract.upper() == selector
    ]
    if not matching_symbols:
        raise ValueError(f"Binance USDM delivery selector {contract!r} was not found.")
    if len(matching_symbols) > 1:
        raise ValueError(
            f"Binance USDM delivery selector {contract!r} matched multiple contracts: "
            f"{[symbol.symbol for symbol in matching_symbols]!r}."
        )

    target_symbol = matching_symbols[0]
    asset_info_by_symbol = load_binance_usdm_asset_info(futures_exchange_info)
    currency_symbols = sorted(
        {
            target_symbol.base_asset.upper(),
            target_symbol.quote_asset.upper(),
            target_symbol.margin_asset.upper(),
        }
    )
    currencies = [
        _build_currency_definition(
            asset_symbol,
            asset_info_by_symbol=asset_info_by_symbol,
        )
        for asset_symbol in currency_symbols
    ]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }
    spot_pairs_by_symbol = _spot_pair_lookup(spot_exchange_info)
    delivery_future = _build_delivery_future_definition(
        target_symbol,
        currency_identifier_map=currency_identifier_map,
        spot_pairs_by_symbol=spot_pairs_by_symbol,
    )
    return BinanceUsdmDeliveryRegistrationPlan(
        currencies=currencies,
        delivery_futures=[delivery_future],
    )


def apply_binance_usdm_delivery_pricing_configurations(
    *,
    assets_by_unique_identifier: dict[str, Any],
    plan: BinanceUsdmDeliveryRegistrationPlan,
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


def register_binance_usdm_delivery_assets(
    plan: BinanceUsdmDeliveryRegistrationPlan | None = None,
    *,
    timeout: float | None = None,
    attach_pricing_details: bool = False,
    pricing_details_date: dt.datetime | None = None,
) -> dict[str, dict[str, Any]]:
    msc = _load_mainsequence_client()
    plan = plan or build_binance_usdm_delivery_registration_plan()

    currency_assets = msc.Asset.batch_get_or_register_custom_assets(
        [asset.to_mainsequence_payload() for asset in plan.currencies],
        timeout=timeout,
    )
    currencies_by_uid = {asset.unique_identifier: asset for asset in currency_assets}

    delivery_assets = msc.Asset.batch_get_or_register_custom_assets(
        [asset.to_mainsequence_payload() for asset in plan.delivery_futures],
        timeout=timeout,
    )
    delivery_by_uid = {asset.unique_identifier: asset for asset in delivery_assets}

    if attach_pricing_details:
        assets_by_uid = {
            **currencies_by_uid,
            **delivery_by_uid,
        }
        apply_binance_usdm_delivery_pricing_configurations(
            assets_by_unique_identifier=assets_by_uid,
            plan=plan,
            pricing_details_date=pricing_details_date,
            timeout=timeout,
        )

    return {
        "currencies": currencies_by_uid,
        "delivery_futures": delivery_by_uid,
    }
