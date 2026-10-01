from __future__ import annotations

import datetime as dt
import json
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from ..settings import (
    BINANCE_COINM_FUTURES_MARKET_TYPE,
    BINANCE_COINM_FUTURES_TYPE,
    BINANCE_COINM_FUTURES_UID_SUFFIX,
    BINANCE_COINM_FUTURES_VENUE,
    COINM_DELIVERY_CONTRACT_TYPES,
    COINM_PERPETUAL_CONTRACT_TYPE,
)
from .binance_coinm_futures_source import (
    BinanceCoinmSymbol,
    fetch_binance_coinm_futures_exchange_info,
    find_binance_coinm_symbol,
    load_binance_coinm_symbols,
)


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
        }
        if asset_id is not None:
            instrument_payload["main_sequence_asset_id"] = asset_id

        return {
            "instrument": instrument_payload,
            "pricing_details_date": as_of.timestamp(),
        }


class BinanceCoinmCurrencyAssetDefinition(BaseModel):
    asset_symbol: str
    unique_identifier: str
    pricing_configuration: BinanceCoinmPricingConfiguration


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


def _build_coinm_currency_definition(asset_symbol: str) -> BinanceCoinmCurrencyAssetDefinition:
    upper_symbol = asset_symbol.upper()
    unique_identifier = build_coinm_currency_unique_identifier(upper_symbol)
    pricing_configuration = BinanceCoinmPricingConfiguration(
        asset_kind=BinanceCoinmAssetKind.CURRENCY,
        unique_identifier=unique_identifier,
        base_asset=unique_identifier,
        margin_asset=unique_identifier,
        base_asset_symbol=upper_symbol,
        margin_asset_symbol=upper_symbol,
    )
    return BinanceCoinmCurrencyAssetDefinition(
        asset_symbol=upper_symbol,
        unique_identifier=unique_identifier,
        pricing_configuration=pricing_configuration,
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
    target_symbol = find_binance_coinm_symbol(contract, exchange_info=exchange_info)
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
