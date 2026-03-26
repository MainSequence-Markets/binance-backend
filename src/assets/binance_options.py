from __future__ import annotations

import datetime as dt
import json
from enum import StrEnum
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field

from .binance_spot import (
    QuantLibCurrencyDescriptor,
    build_spot_pair_unique_identifier,
    fetch_binance_spot_exchange_info,
    load_binance_spot_symbols,
)
from .binance_usdm_futures import (
    _load_mainsequence_client,
    _load_markets_constants,
    _resolve_quantlib_currency,
    _timestamp_ms_to_utc,
)


BINANCE_OPTIONS_EXCHANGE_INFO_URL = "https://eapi.binance.com/eapi/v1/exchangeInfo"
BINANCE_OPTIONS_VENUE = "BINANCE_OPTIONS"
BINANCE_OPTIONS_MARKET_TYPE = "OPTIONS"
BINANCE_OPTIONS_UID_SUFFIX = "__BINANCE_OPTIONS"
DEFAULT_OPTION_SECURITY_TYPE = "OPTION"


class BinanceOptionsAssetKind(StrEnum):
    CURRENCY = "currency"
    OPTION = "option"


class BinanceOptionsUnderlyingContract(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    base_asset: str = Field(alias="baseAsset")
    quote_asset: str = Field(alias="quoteAsset")
    underlying: str
    settle_asset: str = Field(alias="settleAsset")
    naked_sell: bool = Field(alias="nakedSell")


class BinanceOptionAssetInfo(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    name: str


class BinanceOptionSymbol(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    symbol: str
    side: str
    strike_price: str = Field(alias="strikePrice")
    underlying: str
    quote_asset: str = Field(alias="quoteAsset")
    expiry_date_ms: int = Field(alias="expiryDate")
    unit: float
    status: str
    price_scale: int = Field(alias="priceScale")
    quantity_scale: int = Field(alias="quantityScale")
    min_qty: str = Field(alias="minQty")
    max_qty: str = Field(alias="maxQty")
    initial_margin: str = Field(alias="initialMargin")
    maintenance_margin: str = Field(alias="maintenanceMargin")
    min_initial_margin: str = Field(alias="minInitialMargin")
    min_maintenance_margin: str = Field(alias="minMaintenanceMargin")
    liquidation_fee_rate: str = Field(alias="liquidationFeeRate")
    filters: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def symbol_parts(self) -> tuple[str, str, str, str]:
        base_asset, expiry_code, strike_code, side_code = self.symbol.split("-")
        return base_asset, expiry_code, strike_code, side_code

    @property
    def expiry_date(self) -> dt.datetime:
        timestamp = _timestamp_ms_to_utc(self.expiry_date_ms)
        if timestamp is None:
            raise ValueError(f"Expiry date missing for option {self.symbol}")
        return timestamp

    @property
    def expiry_code(self) -> str:
        return self.symbol_parts[1]

    @property
    def strike_code(self) -> str:
        return self.symbol_parts[2]

    @property
    def side_code(self) -> str:
        return self.symbol_parts[3]


class BinanceOptionsPricingConfiguration(BaseModel):
    asset_kind: BinanceOptionsAssetKind
    venue: str = BINANCE_OPTIONS_VENUE
    market_type: str = BINANCE_OPTIONS_MARKET_TYPE
    unique_identifier: str
    base_asset: str
    quote_asset: str | None = None
    settle_asset: str | None = None
    underlying_spot_reference_unique_identifier: str | None = None
    base_asset_symbol: str
    quote_asset_symbol: str | None = None
    settle_asset_symbol: str | None = None
    binance_symbol: str | None = None
    underlying_symbol: str | None = None
    option_side: str | None = None
    strike_price: str | None = None
    expiry_date: dt.datetime | None = None
    contract_unit: float | None = None
    naked_sell_allowed: bool | None = None
    price_scale: int | None = None
    quantity_scale: int | None = None
    min_qty: str | None = None
    max_qty: str | None = None
    initial_margin: str | None = None
    maintenance_margin: str | None = None
    min_initial_margin: str | None = None
    min_maintenance_margin: str | None = None
    liquidation_fee_rate: str | None = None
    quantlib_base_currency: QuantLibCurrencyDescriptor | None = None
    quantlib_quote_currency: QuantLibCurrencyDescriptor | None = None
    quantlib_settle_currency: QuantLibCurrencyDescriptor | None = None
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
            "instrument_type": "binance_option_asset",
            "asset_kind": self.asset_kind.value,
            "venue": self.venue,
            "market_type": self.market_type,
            "unique_identifier": self.unique_identifier,
            "base_asset": self.base_asset,
            "quote_asset": self.quote_asset,
            "settle_asset": self.settle_asset,
            "underlying_spot_reference_unique_identifier": self.underlying_spot_reference_unique_identifier,
            "base_asset_symbol": self.base_asset_symbol,
            "quote_asset_symbol": self.quote_asset_symbol,
            "settle_asset_symbol": self.settle_asset_symbol,
            "binance_symbol": self.binance_symbol,
            "underlying_symbol": self.underlying_symbol,
            "option_side": self.option_side,
            "strike_price": self.strike_price,
            "expiry_date": self.expiry_date.isoformat() if self.expiry_date else None,
            "contract_unit": self.contract_unit,
            "naked_sell_allowed": self.naked_sell_allowed,
            "price_scale": self.price_scale,
            "quantity_scale": self.quantity_scale,
            "min_qty": self.min_qty,
            "max_qty": self.max_qty,
            "initial_margin": self.initial_margin,
            "maintenance_margin": self.maintenance_margin,
            "min_initial_margin": self.min_initial_margin,
            "min_maintenance_margin": self.min_maintenance_margin,
            "liquidation_fee_rate": self.liquidation_fee_rate,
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
                "settle_currency": (
                    self.quantlib_settle_currency.model_dump(mode="json")
                    if self.quantlib_settle_currency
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


class BinanceOptionsCurrencyAssetDefinition(BaseModel):
    asset_symbol: str
    unique_identifier: str
    is_option_asset: bool
    pricing_configuration: BinanceOptionsPricingConfiguration
    quantlib_currency: QuantLibCurrencyDescriptor | None = None

    def to_mainsequence_payload(self) -> dict[str, Any]:
        constants = _load_markets_constants()
        return {
            "unique_identifier": self.unique_identifier,
            "is_tradable": False,
            "security_type": constants.FIGI_SECURITY_TYPE_CRYPTO,
            "security_type_2": constants.FIGI_SECURITY_TYPE_2_CRYPTO,
            "security_market_sector": constants.FIGI_MARKET_SECTOR_CURNCY,
            "snapshot": {
                "name": f"Binance Options Currency {self.asset_symbol}",
                "ticker": self.asset_symbol,
                "exchange_code": constants.BINANCE_EV_SYMBOL,
                "asset_ticker_group_id": self.asset_symbol[:12],
                "venue_specific_properties": {
                    "venue": BINANCE_OPTIONS_VENUE,
                    "market_type": BINANCE_OPTIONS_MARKET_TYPE,
                    "asset_kind": BinanceOptionsAssetKind.CURRENCY.value,
                    "is_option_asset": self.is_option_asset,
                    "pricing_configuration": self.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                },
            },
        }


class BinanceOptionAssetDefinition(BaseModel):
    symbol: str
    status: str
    unique_identifier: str
    option_side: str
    strike_price: str
    expiry_date: dt.datetime
    underlying_symbol: str
    base_asset_symbol: str
    quote_asset_symbol: str
    settle_asset_symbol: str
    base_asset_unique_identifier: str
    quote_asset_unique_identifier: str
    settle_asset_unique_identifier: str
    naked_sell_allowed: bool
    contract_unit: float
    price_scale: int
    quantity_scale: int
    min_qty: str
    max_qty: str
    initial_margin: str
    maintenance_margin: str
    min_initial_margin: str
    min_maintenance_margin: str
    liquidation_fee_rate: str
    underlying_spot_reference_unique_identifier: str | None = None
    pricing_configuration: BinanceOptionsPricingConfiguration

    @property
    def security_type_2(self) -> str:
        return self.option_side.upper()

    def to_mainsequence_payload(self) -> dict[str, Any]:
        constants = _load_markets_constants()
        ticker = (
            f"{self.base_asset_symbol}/{self.quote_asset_symbol} "
            f"{self.expiry_date:%Y-%m-%d} {self.strike_price} {self.option_side}"
        )
        return {
            "unique_identifier": self.unique_identifier,
            "is_tradable": self.status == "TRADING",
            "security_type": DEFAULT_OPTION_SECURITY_TYPE,
            "security_type_2": self.security_type_2,
            "security_market_sector": constants.FIGI_MARKET_SECTOR_CURNCY,
            "snapshot": {
                "name": ticker,
                "ticker": ticker,
                "exchange_code": constants.BINANCE_EV_SYMBOL,
                "asset_ticker_group_id": self.base_asset_symbol[:12],
                "venue_specific_properties": {
                    "venue": BINANCE_OPTIONS_VENUE,
                    "market_type": BINANCE_OPTIONS_MARKET_TYPE,
                    "asset_kind": BinanceOptionsAssetKind.OPTION.value,
                    "binance_symbol": self.symbol,
                    "status": self.status,
                    "option_side": self.option_side,
                    "strike_price": self.strike_price,
                    "expiry_date": self.expiry_date.isoformat(),
                    "underlying_symbol": self.underlying_symbol,
                    "underlying_spot_reference_unique_identifier": self.underlying_spot_reference_unique_identifier,
                    "base_asset": self.base_asset_unique_identifier,
                    "quote_asset": self.quote_asset_unique_identifier,
                    "settle_asset": self.settle_asset_unique_identifier,
                    "naked_sell_allowed": self.naked_sell_allowed,
                    "contract_unit": self.contract_unit,
                    "price_scale": self.price_scale,
                    "quantity_scale": self.quantity_scale,
                    "min_qty": self.min_qty,
                    "max_qty": self.max_qty,
                    "initial_margin": self.initial_margin,
                    "maintenance_margin": self.maintenance_margin,
                    "min_initial_margin": self.min_initial_margin,
                    "min_maintenance_margin": self.min_maintenance_margin,
                    "liquidation_fee_rate": self.liquidation_fee_rate,
                    "pricing_configuration": self.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                },
            },
        }


class BinanceOptionsRegistrationPlan(BaseModel):
    generated_at: dt.datetime = Field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc),
    )
    currencies: list[BinanceOptionsCurrencyAssetDefinition]
    options: list[BinanceOptionAssetDefinition]

    def summary(self) -> dict[str, int]:
        return {
            "currency_assets": len(self.currencies),
            "options": len(self.options),
        }

    def pricing_configurations(self) -> dict[str, BinanceOptionsPricingConfiguration]:
        configs = {asset.unique_identifier: asset.pricing_configuration for asset in self.currencies}
        configs.update({asset.unique_identifier: asset.pricing_configuration for asset in self.options})
        return configs


def build_options_currency_unique_identifier(asset_symbol: str) -> str:
    return f"{asset_symbol.upper()}{BINANCE_OPTIONS_UID_SUFFIX}"


def build_option_unique_identifier(
    base_asset_symbol: str,
    quote_asset_symbol: str,
    expiry_code: str,
    strike_code: str,
    side_code: str,
) -> str:
    return (
        f"{base_asset_symbol.upper()}/{quote_asset_symbol.upper()}_"
        f"{expiry_code.upper()}_{strike_code.upper()}_{side_code.upper()}"
        f"{BINANCE_OPTIONS_UID_SUFFIX}"
    )


def fetch_binance_options_exchange_info(
    url: str = BINANCE_OPTIONS_EXCHANGE_INFO_URL,
) -> dict[str, Any]:
    request = Request(url, headers={"User-Agent": "mainsequence-binance-connectors"})
    try:
        with urlopen(request) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(f"Binance options exchangeInfo request failed with HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"Binance options exchangeInfo request failed: {exc.reason}") from exc


def load_binance_options_underlyings(
    exchange_info: dict[str, Any],
) -> dict[str, BinanceOptionsUnderlyingContract]:
    return {
        contract.underlying.upper(): contract
        for contract in (
            BinanceOptionsUnderlyingContract.model_validate(raw_contract)
            for raw_contract in exchange_info.get("optionContracts", [])
        )
    }


def load_binance_option_assets(
    exchange_info: dict[str, Any],
) -> set[str]:
    return {
        asset.name.upper()
        for asset in (
            BinanceOptionAssetInfo.model_validate(raw_asset)
            for raw_asset in exchange_info.get("optionAssets", [])
        )
    }


def load_binance_option_symbols(exchange_info: dict[str, Any]) -> list[BinanceOptionSymbol]:
    symbols = [
        BinanceOptionSymbol.model_validate(raw_symbol)
        for raw_symbol in exchange_info.get("optionSymbols", [])
        if raw_symbol.get("status") == "TRADING"
    ]
    return sorted(symbols, key=lambda item: item.symbol)


def _spot_pair_lookup(spot_exchange_info: dict[str, Any] | None) -> dict[str, str]:
    if spot_exchange_info is None:
        return {}

    spot_symbols = load_binance_spot_symbols(spot_exchange_info)
    return {
        symbol.symbol.upper(): build_spot_pair_unique_identifier(
            symbol.base_asset,
            symbol.quote_asset,
        )
        for symbol in spot_symbols
    }


def _build_currency_definition(
    asset_symbol: str,
    *,
    option_assets: set[str],
) -> BinanceOptionsCurrencyAssetDefinition:
    upper_symbol = asset_symbol.upper()
    unique_identifier = build_options_currency_unique_identifier(upper_symbol)
    quantlib_currency = _resolve_quantlib_currency(upper_symbol)
    pricing_configuration = BinanceOptionsPricingConfiguration(
        asset_kind=BinanceOptionsAssetKind.CURRENCY,
        unique_identifier=unique_identifier,
        base_asset=unique_identifier,
        base_asset_symbol=upper_symbol,
        quantlib_base_currency=quantlib_currency,
        quantlib_exchange_rate_supported=quantlib_currency is not None,
    )
    return BinanceOptionsCurrencyAssetDefinition(
        asset_symbol=upper_symbol,
        unique_identifier=unique_identifier,
        is_option_asset=upper_symbol in option_assets,
        pricing_configuration=pricing_configuration,
        quantlib_currency=quantlib_currency,
    )


def _build_option_definition(
    symbol: BinanceOptionSymbol,
    *,
    underlyings_by_symbol: dict[str, BinanceOptionsUnderlyingContract],
    currency_identifier_map: dict[str, str],
    spot_pairs_by_symbol: dict[str, str],
) -> BinanceOptionAssetDefinition:
    underlying_contract = underlyings_by_symbol[symbol.underlying.upper()]
    base_symbol = underlying_contract.base_asset.upper()
    quote_symbol = underlying_contract.quote_asset.upper()
    settle_symbol = underlying_contract.settle_asset.upper()
    unique_identifier = build_option_unique_identifier(
        base_symbol,
        quote_symbol,
        symbol.expiry_code,
        symbol.strike_code,
        symbol.side_code,
    )
    quantlib_base_currency = _resolve_quantlib_currency(base_symbol)
    quantlib_quote_currency = _resolve_quantlib_currency(quote_symbol)
    quantlib_settle_currency = _resolve_quantlib_currency(settle_symbol)
    underlying_spot_reference_unique_identifier = spot_pairs_by_symbol.get(symbol.underlying.upper())

    pricing_configuration = BinanceOptionsPricingConfiguration(
        asset_kind=BinanceOptionsAssetKind.OPTION,
        unique_identifier=unique_identifier,
        base_asset=currency_identifier_map[base_symbol],
        quote_asset=currency_identifier_map[quote_symbol],
        settle_asset=currency_identifier_map[settle_symbol],
        underlying_spot_reference_unique_identifier=underlying_spot_reference_unique_identifier,
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        settle_asset_symbol=settle_symbol,
        binance_symbol=symbol.symbol,
        underlying_symbol=symbol.underlying,
        option_side=symbol.side,
        strike_price=symbol.strike_price,
        expiry_date=symbol.expiry_date,
        contract_unit=symbol.unit,
        naked_sell_allowed=underlying_contract.naked_sell,
        price_scale=symbol.price_scale,
        quantity_scale=symbol.quantity_scale,
        min_qty=symbol.min_qty,
        max_qty=symbol.max_qty,
        initial_margin=symbol.initial_margin,
        maintenance_margin=symbol.maintenance_margin,
        min_initial_margin=symbol.min_initial_margin,
        min_maintenance_margin=symbol.min_maintenance_margin,
        liquidation_fee_rate=symbol.liquidation_fee_rate,
        quantlib_base_currency=quantlib_base_currency,
        quantlib_quote_currency=quantlib_quote_currency,
        quantlib_settle_currency=quantlib_settle_currency,
        quantlib_exchange_rate_supported=(
            quantlib_base_currency is not None and quantlib_quote_currency is not None
        ),
    )
    return BinanceOptionAssetDefinition(
        symbol=symbol.symbol,
        status=symbol.status,
        unique_identifier=unique_identifier,
        option_side=symbol.side,
        strike_price=symbol.strike_price,
        expiry_date=symbol.expiry_date,
        underlying_symbol=symbol.underlying,
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        settle_asset_symbol=settle_symbol,
        base_asset_unique_identifier=currency_identifier_map[base_symbol],
        quote_asset_unique_identifier=currency_identifier_map[quote_symbol],
        settle_asset_unique_identifier=currency_identifier_map[settle_symbol],
        naked_sell_allowed=underlying_contract.naked_sell,
        contract_unit=symbol.unit,
        price_scale=symbol.price_scale,
        quantity_scale=symbol.quantity_scale,
        min_qty=symbol.min_qty,
        max_qty=symbol.max_qty,
        initial_margin=symbol.initial_margin,
        maintenance_margin=symbol.maintenance_margin,
        min_initial_margin=symbol.min_initial_margin,
        min_maintenance_margin=symbol.min_maintenance_margin,
        liquidation_fee_rate=symbol.liquidation_fee_rate,
        underlying_spot_reference_unique_identifier=underlying_spot_reference_unique_identifier,
        pricing_configuration=pricing_configuration,
    )


def build_binance_options_registration_plan(
    exchange_info: dict[str, Any] | None = None,
    *,
    spot_exchange_info: dict[str, Any] | None = None,
) -> BinanceOptionsRegistrationPlan:
    exchange_info = exchange_info or fetch_binance_options_exchange_info()
    if spot_exchange_info is None:
        spot_exchange_info = fetch_binance_spot_exchange_info()

    underlyings_by_symbol = load_binance_options_underlyings(exchange_info)
    option_assets = load_binance_option_assets(exchange_info)
    option_symbols = load_binance_option_symbols(exchange_info)

    currency_symbols = sorted(
        option_assets
        | {contract.base_asset.upper() for contract in underlyings_by_symbol.values()}
        | {contract.quote_asset.upper() for contract in underlyings_by_symbol.values()}
        | {contract.settle_asset.upper() for contract in underlyings_by_symbol.values()}
    )
    currencies = [
        _build_currency_definition(asset_symbol, option_assets=option_assets)
        for asset_symbol in currency_symbols
    ]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }
    spot_pairs_by_symbol = _spot_pair_lookup(spot_exchange_info)
    options = [
        _build_option_definition(
            symbol,
            underlyings_by_symbol=underlyings_by_symbol,
            currency_identifier_map=currency_identifier_map,
            spot_pairs_by_symbol=spot_pairs_by_symbol,
        )
        for symbol in option_symbols
    ]
    return BinanceOptionsRegistrationPlan(
        currencies=currencies,
        options=options,
    )


def build_single_option_registration_plan(
    symbol: str | None = None,
    exchange_info: dict[str, Any] | None = None,
    *,
    spot_exchange_info: dict[str, Any] | None = None,
) -> BinanceOptionsRegistrationPlan:
    exchange_info = exchange_info or fetch_binance_options_exchange_info()
    if spot_exchange_info is None:
        spot_exchange_info = fetch_binance_spot_exchange_info()

    underlyings_by_symbol = load_binance_options_underlyings(exchange_info)
    option_assets = load_binance_option_assets(exchange_info)
    option_symbols = load_binance_option_symbols(exchange_info)

    if not option_symbols:
        raise ValueError("No tradable Binance options were returned by exchangeInfo.")

    if symbol is None:
        target_symbol = option_symbols[0]
    else:
        selector = symbol.strip().upper()
        matches = [
            option_symbol
            for option_symbol in option_symbols
            if option_symbol.symbol.upper() == selector
        ]
        if not matches:
            raise ValueError(f"Binance option selector {symbol!r} was not found.")
        if len(matches) > 1:
            raise ValueError(
                f"Binance option selector {symbol!r} matched multiple contracts: "
                f"{[option_symbol.symbol for option_symbol in matches]!r}."
            )
        target_symbol = matches[0]

    underlying_contract = underlyings_by_symbol[target_symbol.underlying.upper()]
    currency_symbols = sorted(
        option_assets
        | {
            underlying_contract.base_asset.upper(),
            underlying_contract.quote_asset.upper(),
            underlying_contract.settle_asset.upper(),
        }
    )
    currencies = [
        _build_currency_definition(asset_symbol, option_assets=option_assets)
        for asset_symbol in currency_symbols
    ]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }
    spot_pairs_by_symbol = _spot_pair_lookup(spot_exchange_info)
    option = _build_option_definition(
        target_symbol,
        underlyings_by_symbol=underlyings_by_symbol,
        currency_identifier_map=currency_identifier_map,
        spot_pairs_by_symbol=spot_pairs_by_symbol,
    )
    return BinanceOptionsRegistrationPlan(
        currencies=currencies,
        options=[option],
    )


def apply_binance_options_pricing_configurations(
    *,
    assets_by_unique_identifier: dict[str, Any],
    plan: BinanceOptionsRegistrationPlan,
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


def register_binance_options_assets(
    plan: BinanceOptionsRegistrationPlan | None = None,
    *,
    timeout: float | None = None,
    attach_pricing_details: bool = False,
    pricing_details_date: dt.datetime | None = None,
) -> dict[str, dict[str, Any]]:
    msc = _load_mainsequence_client()
    plan = plan or build_binance_options_registration_plan()

    currency_assets = msc.Asset.batch_get_or_register_custom_assets(
        [asset.to_mainsequence_payload() for asset in plan.currencies],
        timeout=timeout,
    )
    currencies_by_uid = {asset.unique_identifier: asset for asset in currency_assets}

    option_assets = msc.Asset.batch_get_or_register_custom_assets(
        [asset.to_mainsequence_payload() for asset in plan.options],
        timeout=timeout,
    )
    options_by_uid = {asset.unique_identifier: asset for asset in option_assets}

    if attach_pricing_details:
        assets_by_uid = {
            **currencies_by_uid,
            **options_by_uid,
        }
        apply_binance_options_pricing_configurations(
            assets_by_unique_identifier=assets_by_uid,
            plan=plan,
            pricing_details_date=pricing_details_date,
            timeout=timeout,
        )

    return {
        "currencies": currencies_by_uid,
        "options": options_by_uid,
    }
