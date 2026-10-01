from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from ..settings import (
    BINANCE_FUTURES_MARKET_TYPE,
    BINANCE_FUTURES_TYPE,
    BINANCE_FUTURES_VENUE,
)
from .binance_spot_source import fetch_binance_spot_exchange_info
from .binance_usdm_futures import (
    BinanceUsdmCurrencyAssetDefinition,
    _build_currency_definition,
    _spot_pair_lookup,
)
from .binance_usdm_futures_source import (
    BinanceUsdmDeliverySymbol,
    fetch_binance_usdm_futures_exchange_info,
    find_binance_usdm_delivery_symbol,
    load_binance_usdm_asset_info,
    load_binance_usdm_delivery_symbols,
)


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
        }
        if asset_id is not None:
            instrument_payload["main_sequence_asset_id"] = asset_id

        return {
            "instrument": instrument_payload,
            "pricing_details_date": as_of.timestamp(),
        }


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

    target_symbol = find_binance_usdm_delivery_symbol(
        contract,
        exchange_info=futures_exchange_info,
    )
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
