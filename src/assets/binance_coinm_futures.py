from __future__ import annotations

import datetime as dt
import json
from enum import StrEnum
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import BaseModel, ConfigDict, Field

from .binance_spot import QuantLibCurrencyDescriptor
from .binance_usdm_futures import (
    _load_mainsequence_client,
    _load_markets_constants,
    _resolve_quantlib_currency,
    _timestamp_ms_to_utc,
)


BINANCE_COINM_FUTURES_EXCHANGE_INFO_URL = "https://dapi.binance.com/dapi/v1/exchangeInfo"
BINANCE_COINM_FUTURES_VENUE = "BINANCE_COIN_FUTURES"
BINANCE_COINM_FUTURES_MARKET_TYPE = "COINM"
BINANCE_COINM_FUTURES_UID_SUFFIX = "__BINANCE_COIN_FUTURES"
BINANCE_COINM_FUTURES_TYPE = "COIN_MARGINED"
COINM_PERPETUAL_CONTRACT_TYPE = "PERPETUAL"
COINM_DELIVERY_CONTRACT_TYPES = {"CURRENT_QUARTER", "NEXT_QUARTER"}


class BinanceCoinmAssetKind(StrEnum):
    CURRENCY = "currency"
    COINM_PERPETUAL = "coinm_perpetual"
    COINM_DELIVERY_FUTURE = "coinm_delivery_future"


class BinanceCoinmPricingConfiguration(BaseModel):
    asset_kind: BinanceCoinmAssetKind
    venue: str = BINANCE_COINM_FUTURES_VENUE
    market_type: str = BINANCE_COINM_FUTURES_MARKET_TYPE
    futures_type: str = BINANCE_COINM_FUTURES_TYPE
    unique_identifier: str
    base_asset: str
    quote_asset: str | None = None
    margin_asset: str | None = None
    base_asset_symbol: str
    quote_asset_symbol: str | None = None
    margin_asset_symbol: str | None = None
    binance_symbol: str | None = None
    contract_type: str | None = None
    contract_status: str | None = None
    maturity_code: str | None = None
    delivery_date: dt.datetime | None = None
    onboard_date: dt.datetime | None = None
    contract_size: float | None = None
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
            "instrument_type": "binance_coinm_future_asset",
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
            "contract_status": self.contract_status,
            "maturity_code": self.maturity_code,
            "delivery_date": (
                self.delivery_date.isoformat() if self.delivery_date else None
            ),
            "onboard_date": self.onboard_date.isoformat() if self.onboard_date else None,
            "contract_size": self.contract_size,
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


class BinanceCoinmSymbol(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    symbol: str
    pair: str
    contract_type: str = Field(alias="contractType")
    contract_status: str = Field(alias="contractStatus")
    base_asset: str = Field(alias="baseAsset")
    quote_asset: str = Field(alias="quoteAsset")
    margin_asset: str = Field(alias="marginAsset")
    delivery_date_ms: int = Field(alias="deliveryDate")
    onboard_date_ms: int = Field(alias="onboardDate")
    contract_size: float | None = Field(default=None, alias="contractSize")
    underlying_type: str | None = Field(default=None, alias="underlyingType")
    underlying_sub_type: list[str] = Field(
        default_factory=list,
        alias="underlyingSubType",
    )

    @property
    def maturity_code(self) -> str:
        if self.contract_type == COINM_PERPETUAL_CONTRACT_TYPE:
            return "PERPETUAL"
        return self.symbol.rsplit("_", maxsplit=1)[-1]

    @property
    def display_symbol(self) -> str:
        return f"{self.base_asset}/{self.quote_asset}"

    @property
    def display_contract(self) -> str:
        suffix = "PERP" if self.contract_type == COINM_PERPETUAL_CONTRACT_TYPE else self.maturity_code
        return f"{self.display_symbol}_{suffix}"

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


class BinanceCoinmCurrencyAssetDefinition(BaseModel):
    asset_symbol: str
    unique_identifier: str
    pricing_configuration: BinanceCoinmPricingConfiguration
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
                "name": f"Binance Coin-M Futures Currency {self.asset_symbol}",
                "ticker": self.asset_symbol,
                "exchange_code": constants.BINANCE_FUTURES_EV_SYMBOL,
                "asset_ticker_group_id": self.asset_symbol[:12],
                "venue_specific_properties": {
                    "venue": BINANCE_COINM_FUTURES_VENUE,
                    "market_type": BINANCE_COINM_FUTURES_MARKET_TYPE,
                    "asset_kind": BinanceCoinmAssetKind.CURRENCY.value,
                    "pricing_configuration": self.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                },
            },
        }


class BinanceCoinmContractAssetDefinition(BaseModel):
    symbol: str
    pair: str
    unique_identifier: str
    base_asset_symbol: str
    quote_asset_symbol: str
    margin_asset_symbol: str
    base_asset_unique_identifier: str
    quote_asset_unique_identifier: str
    margin_asset_unique_identifier: str
    contract_type: str
    contract_status: str
    maturity_code: str
    delivery_date: dt.datetime
    onboard_date: dt.datetime
    contract_size: float | None = None
    underlying_type: str | None = None
    underlying_sub_type: list[str] = Field(default_factory=list)
    pricing_configuration: BinanceCoinmPricingConfiguration

    @property
    def is_perpetual(self) -> bool:
        return self.contract_type == COINM_PERPETUAL_CONTRACT_TYPE

    def to_mainsequence_payload(self) -> dict[str, Any]:
        constants = _load_markets_constants()
        ticker = f"{self.base_asset_symbol}/{self.quote_asset_symbol}"
        security_type_2 = (
            constants.FIGI_SECURITY_TYPE_2_PERPETUAL if self.is_perpetual else self.contract_type
        )
        name = (
            f"{ticker} PERPETUAL"
            if self.is_perpetual
            else f"{ticker} {self.delivery_date:%Y-%m-%d}"
        )
        asset_kind = (
            BinanceCoinmAssetKind.COINM_PERPETUAL.value
            if self.is_perpetual
            else BinanceCoinmAssetKind.COINM_DELIVERY_FUTURE.value
        )
        return {
            "unique_identifier": self.unique_identifier,
            "is_tradable": self.contract_status == "TRADING",
            "security_type": constants.FIGI_SECURITY_TYPE_GENERIC_CURRENCY_FUTURE,
            "security_type_2": security_type_2,
            "security_market_sector": constants.FIGI_MARKET_SECTOR_CURNCY,
            "snapshot": {
                "name": name,
                "ticker": ticker,
                "exchange_code": constants.BINANCE_FUTURES_EV_SYMBOL,
                "asset_ticker_group_id": self.base_asset_symbol[:12],
                "venue_specific_properties": {
                    "venue": BINANCE_COINM_FUTURES_VENUE,
                    "market_type": BINANCE_COINM_FUTURES_MARKET_TYPE,
                    "futures_type": BINANCE_COINM_FUTURES_TYPE,
                    "asset_kind": asset_kind,
                    "binance_symbol": self.symbol,
                    "pair": self.pair,
                    "contract_type": self.contract_type,
                    "contract_status": self.contract_status,
                    "maturity_code": self.maturity_code,
                    "base_asset": self.base_asset_unique_identifier,
                    "quote_asset": self.quote_asset_unique_identifier,
                    "margin_asset": self.margin_asset_unique_identifier,
                    "delivery_date": self.delivery_date.isoformat(),
                    "onboard_date": self.onboard_date.isoformat(),
                    "contract_size": self.contract_size,
                    "underlying_type": self.underlying_type,
                    "underlying_sub_type": self.underlying_sub_type,
                    "pricing_configuration": self.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                },
            },
        }


class BinanceCoinmRegistrationPlan(BaseModel):
    generated_at: dt.datetime = Field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc),
    )
    futures_type: str = BINANCE_COINM_FUTURES_TYPE
    currencies: list[BinanceCoinmCurrencyAssetDefinition]
    perpetuals: list[BinanceCoinmContractAssetDefinition]
    delivery_futures: list[BinanceCoinmContractAssetDefinition]

    def summary(self) -> dict[str, int]:
        return {
            "currency_assets": len(self.currencies),
            "coinm_perpetuals": len(self.perpetuals),
            "coinm_delivery_futures": len(self.delivery_futures),
        }

    def pricing_configurations(self) -> dict[str, BinanceCoinmPricingConfiguration]:
        configs = {asset.unique_identifier: asset.pricing_configuration for asset in self.currencies}
        configs.update({asset.unique_identifier: asset.pricing_configuration for asset in self.perpetuals})
        configs.update(
            {asset.unique_identifier: asset.pricing_configuration for asset in self.delivery_futures}
        )
        return configs


def build_coinm_currency_unique_identifier(asset_symbol: str) -> str:
    return f"{asset_symbol.upper()}{BINANCE_COINM_FUTURES_UID_SUFFIX}"


def build_coinm_perpetual_unique_identifier(base_asset_symbol: str, quote_asset_symbol: str) -> str:
    return f"{base_asset_symbol.upper()}/{quote_asset_symbol.upper()}{BINANCE_COINM_FUTURES_UID_SUFFIX}"


def build_coinm_delivery_future_unique_identifier(
    base_asset_symbol: str,
    quote_asset_symbol: str,
    maturity_code: str,
) -> str:
    return (
        f"{base_asset_symbol.upper()}/{quote_asset_symbol.upper()}_{maturity_code.upper()}"
        f"{BINANCE_COINM_FUTURES_UID_SUFFIX}"
    )


def fetch_binance_coinm_futures_exchange_info(
    url: str = BINANCE_COINM_FUTURES_EXCHANGE_INFO_URL,
) -> dict[str, Any]:
    request = Request(url, headers={"User-Agent": "mainsequence-binance-connectors"})
    try:
        with urlopen(request) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(f"Binance COIN-M exchangeInfo request failed with HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"Binance COIN-M exchangeInfo request failed: {exc.reason}") from exc


def load_binance_coinm_symbols(exchange_info: dict[str, Any]) -> list[BinanceCoinmSymbol]:
    symbols: list[BinanceCoinmSymbol] = []
    for raw_symbol in exchange_info.get("symbols", []):
        symbol = BinanceCoinmSymbol.model_validate(raw_symbol)
        if symbol.contract_status == "TRADING" and (
            symbol.contract_type == COINM_PERPETUAL_CONTRACT_TYPE
            or symbol.contract_type in COINM_DELIVERY_CONTRACT_TYPES
        ):
            symbols.append(symbol)
    return sorted(symbols, key=lambda item: item.symbol)


def _build_coinm_currency_definition(asset_symbol: str) -> BinanceCoinmCurrencyAssetDefinition:
    upper_symbol = asset_symbol.upper()
    unique_identifier = build_coinm_currency_unique_identifier(upper_symbol)
    quantlib_currency = _resolve_quantlib_currency(upper_symbol)
    pricing_configuration = BinanceCoinmPricingConfiguration(
        asset_kind=BinanceCoinmAssetKind.CURRENCY,
        unique_identifier=unique_identifier,
        base_asset=unique_identifier,
        margin_asset=unique_identifier,
        base_asset_symbol=upper_symbol,
        margin_asset_symbol=upper_symbol,
        quantlib_base_currency=quantlib_currency,
        quantlib_margin_currency=quantlib_currency,
        quantlib_exchange_rate_supported=quantlib_currency is not None,
    )
    return BinanceCoinmCurrencyAssetDefinition(
        asset_symbol=upper_symbol,
        unique_identifier=unique_identifier,
        pricing_configuration=pricing_configuration,
        quantlib_currency=quantlib_currency,
    )


def _build_coinm_contract_definition(
    symbol: BinanceCoinmSymbol,
    *,
    currency_identifier_map: dict[str, str],
) -> BinanceCoinmContractAssetDefinition:
    base_symbol = symbol.base_asset.upper()
    quote_symbol = symbol.quote_asset.upper()
    margin_symbol = symbol.margin_asset.upper()

    if symbol.contract_type == COINM_PERPETUAL_CONTRACT_TYPE:
        unique_identifier = build_coinm_perpetual_unique_identifier(base_symbol, quote_symbol)
        asset_kind = BinanceCoinmAssetKind.COINM_PERPETUAL
    else:
        unique_identifier = build_coinm_delivery_future_unique_identifier(
            base_symbol,
            quote_symbol,
            symbol.maturity_code,
        )
        asset_kind = BinanceCoinmAssetKind.COINM_DELIVERY_FUTURE

    quantlib_base_currency = _resolve_quantlib_currency(base_symbol)
    quantlib_quote_currency = _resolve_quantlib_currency(quote_symbol)
    quantlib_margin_currency = _resolve_quantlib_currency(margin_symbol)

    pricing_configuration = BinanceCoinmPricingConfiguration(
        asset_kind=asset_kind,
        unique_identifier=unique_identifier,
        base_asset=currency_identifier_map[base_symbol],
        quote_asset=currency_identifier_map[quote_symbol],
        margin_asset=currency_identifier_map[margin_symbol],
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        margin_asset_symbol=margin_symbol,
        binance_symbol=symbol.symbol,
        contract_type=symbol.contract_type,
        contract_status=symbol.contract_status,
        maturity_code=symbol.maturity_code,
        delivery_date=symbol.delivery_date,
        onboard_date=symbol.onboard_date,
        contract_size=symbol.contract_size,
        quantlib_base_currency=quantlib_base_currency,
        quantlib_quote_currency=quantlib_quote_currency,
        quantlib_margin_currency=quantlib_margin_currency,
        quantlib_exchange_rate_supported=(
            quantlib_base_currency is not None and quantlib_quote_currency is not None
        ),
    )
    return BinanceCoinmContractAssetDefinition(
        symbol=symbol.symbol,
        pair=symbol.pair,
        unique_identifier=unique_identifier,
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        margin_asset_symbol=margin_symbol,
        base_asset_unique_identifier=currency_identifier_map[base_symbol],
        quote_asset_unique_identifier=currency_identifier_map[quote_symbol],
        margin_asset_unique_identifier=currency_identifier_map[margin_symbol],
        contract_type=symbol.contract_type,
        contract_status=symbol.contract_status,
        maturity_code=symbol.maturity_code,
        delivery_date=symbol.delivery_date,
        onboard_date=symbol.onboard_date,
        contract_size=symbol.contract_size,
        underlying_type=symbol.underlying_type,
        underlying_sub_type=symbol.underlying_sub_type,
        pricing_configuration=pricing_configuration,
    )


def build_binance_coinm_futures_registration_plan(
    exchange_info: dict[str, Any] | None = None,
) -> BinanceCoinmRegistrationPlan:
    exchange_info = exchange_info or fetch_binance_coinm_futures_exchange_info()
    symbols = load_binance_coinm_symbols(exchange_info)

    currency_symbols = sorted(
        {symbol.base_asset.upper() for symbol in symbols}
        | {symbol.quote_asset.upper() for symbol in symbols}
        | {symbol.margin_asset.upper() for symbol in symbols}
    )
    currencies = [_build_coinm_currency_definition(asset_symbol) for asset_symbol in currency_symbols]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }

    contracts = [
        _build_coinm_contract_definition(
            symbol,
            currency_identifier_map=currency_identifier_map,
        )
        for symbol in symbols
    ]
    perpetuals = [contract for contract in contracts if contract.contract_type == COINM_PERPETUAL_CONTRACT_TYPE]
    delivery_futures = [contract for contract in contracts if contract.contract_type in COINM_DELIVERY_CONTRACT_TYPES]
    return BinanceCoinmRegistrationPlan(
        currencies=currencies,
        perpetuals=perpetuals,
        delivery_futures=delivery_futures,
    )


def build_single_coinm_registration_plan(
    contract: str,
    exchange_info: dict[str, Any] | None = None,
) -> BinanceCoinmRegistrationPlan:
    exchange_info = exchange_info or fetch_binance_coinm_futures_exchange_info()
    selector = contract.strip().upper()
    symbols = load_binance_coinm_symbols(exchange_info)
    matching_symbols = [
        symbol
        for symbol in symbols
        if symbol.symbol.upper() == selector or symbol.display_contract.upper() == selector
    ]
    if not matching_symbols:
        raise ValueError(f"Binance COIN-M selector {contract!r} was not found.")
    if len(matching_symbols) > 1:
        raise ValueError(
            f"Binance COIN-M selector {contract!r} matched multiple contracts: "
            f"{[symbol.symbol for symbol in matching_symbols]!r}."
        )

    target_symbol = matching_symbols[0]
    currency_symbols = sorted(
        {
            target_symbol.base_asset.upper(),
            target_symbol.quote_asset.upper(),
            target_symbol.margin_asset.upper(),
        }
    )
    currencies = [_build_coinm_currency_definition(asset_symbol) for asset_symbol in currency_symbols]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }
    contract_asset = _build_coinm_contract_definition(
        target_symbol,
        currency_identifier_map=currency_identifier_map,
    )
    perpetuals = [contract_asset] if contract_asset.contract_type == COINM_PERPETUAL_CONTRACT_TYPE else []
    delivery_futures = (
        [contract_asset] if contract_asset.contract_type in COINM_DELIVERY_CONTRACT_TYPES else []
    )
    return BinanceCoinmRegistrationPlan(
        currencies=currencies,
        perpetuals=perpetuals,
        delivery_futures=delivery_futures,
    )


def apply_binance_coinm_pricing_configurations(
    *,
    assets_by_unique_identifier: dict[str, Any],
    plan: BinanceCoinmRegistrationPlan,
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


def register_binance_coinm_futures_assets(
    plan: BinanceCoinmRegistrationPlan | None = None,
    *,
    timeout: float | None = None,
    attach_pricing_details: bool = False,
    pricing_details_date: dt.datetime | None = None,
) -> dict[str, dict[str, Any]]:
    msc = _load_mainsequence_client()
    plan = plan or build_binance_coinm_futures_registration_plan()

    currency_assets = msc.Asset.batch_get_or_register_custom_assets(
        [asset.to_mainsequence_payload() for asset in plan.currencies],
        timeout=timeout,
    )
    currencies_by_uid = {asset.unique_identifier: asset for asset in currency_assets}

    perpetual_assets = msc.Asset.batch_get_or_register_custom_assets(
        [asset.to_mainsequence_payload() for asset in plan.perpetuals],
        timeout=timeout,
    )
    perpetuals_by_uid = {asset.unique_identifier: asset for asset in perpetual_assets}

    delivery_assets = msc.Asset.batch_get_or_register_custom_assets(
        [asset.to_mainsequence_payload() for asset in plan.delivery_futures],
        timeout=timeout,
    )
    delivery_by_uid = {asset.unique_identifier: asset for asset in delivery_assets}

    if attach_pricing_details:
        assets_by_uid = {
            **currencies_by_uid,
            **perpetuals_by_uid,
            **delivery_by_uid,
        }
        apply_binance_coinm_pricing_configurations(
            assets_by_unique_identifier=assets_by_uid,
            plan=plan,
            pricing_details_date=pricing_details_date,
            timeout=timeout,
        )

    return {
        "currencies": currencies_by_uid,
        "perpetuals": perpetuals_by_uid,
        "delivery_futures": delivery_by_uid,
    }
