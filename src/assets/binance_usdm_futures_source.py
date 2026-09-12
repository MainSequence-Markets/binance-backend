from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..http_utils import fetch_json
from ..settings import (
    BINANCE_USDM_FUTURES_EXCHANGE_INFO_URL,
    PERPETUAL_CONTRACT_TYPE,
    USDM_DELIVERY_CONTRACT_TYPES,
)


class BinanceUsdmAssetInfo(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    asset_symbol: str = Field(alias="asset")
    margin_available: bool = Field(alias="marginAvailable")
    auto_asset_exchange: str = Field(alias="autoAssetExchange")


class BinanceUsdmSymbolFilter(BaseModel):
    """Typed subset of one Binance USD-M exchange filter."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    filter_type: str = Field(alias="filterType")
    step_size: str | None = Field(default=None, alias="stepSize")


class BinanceUsdmPerpetualSymbol(BaseModel):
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
    filters: list[BinanceUsdmSymbolFilter] = Field(default_factory=list)

    @property
    def display_symbol(self) -> str:
        return f"{self.base_asset}/{self.quote_asset}"

    @property
    def delivery_date(self) -> dt.datetime | None:
        return _timestamp_ms_to_utc(self.delivery_date_ms)

    @property
    def onboard_date(self) -> dt.datetime | None:
        return _timestamp_ms_to_utc(self.onboard_date_ms)

    @property
    def quantity_step(self) -> Decimal:
        lot_sizes = [item.step_size for item in self.filters if item.filter_type == "LOT_SIZE"]
        if len(lot_sizes) != 1 or lot_sizes[0] is None:
            raise ValueError(
                f"Binance USD-M symbol {self.symbol!r} requires exactly one LOT_SIZE.stepSize."
            )
        try:
            value = Decimal(lot_sizes[0])
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError(
                f"Binance USD-M symbol {self.symbol!r} has an invalid LOT_SIZE.stepSize."
            ) from exc
        if not value.is_finite() or value <= 0:
            raise ValueError(
                f"Binance USD-M symbol {self.symbol!r} requires a positive LOT_SIZE.stepSize."
            )
        return value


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


def normalize_usdm_perpetual_symbol(pair: str) -> tuple[str, str]:
    normalized_pair = pair.strip().upper()
    normalized_binance_symbol = normalized_pair.replace("/", "")
    return normalized_pair, normalized_binance_symbol


def _timestamp_ms_to_utc(timestamp_ms: int | None) -> dt.datetime | None:
    if timestamp_ms is None:
        return None
    return dt.datetime.fromtimestamp(timestamp_ms / 1000, tz=dt.timezone.utc)


def fetch_binance_usdm_futures_exchange_info(
    url: str = BINANCE_USDM_FUTURES_EXCHANGE_INFO_URL,
) -> dict[str, Any]:
    return fetch_json(url, source_name="Binance USDM exchangeInfo")


def load_binance_usdm_asset_info(
    exchange_info: dict[str, Any],
) -> dict[str, BinanceUsdmAssetInfo]:
    asset_info_by_symbol: dict[str, BinanceUsdmAssetInfo] = {}
    for raw_asset in exchange_info.get("assets", []):
        asset = BinanceUsdmAssetInfo.model_validate(raw_asset)
        asset_info_by_symbol[asset.asset_symbol.upper()] = asset
    return asset_info_by_symbol


def load_binance_usdm_perpetual_symbols(
    exchange_info: dict[str, Any],
) -> list[BinanceUsdmPerpetualSymbol]:
    perpetuals: list[BinanceUsdmPerpetualSymbol] = []
    for raw_symbol in exchange_info.get("symbols", []):
        symbol = BinanceUsdmPerpetualSymbol.model_validate(raw_symbol)
        if symbol.contract_type == PERPETUAL_CONTRACT_TYPE:
            perpetuals.append(symbol)
    return sorted(perpetuals, key=lambda item: item.symbol)


def load_binance_usdm_delivery_symbols(
    exchange_info: dict[str, Any],
) -> list[BinanceUsdmDeliverySymbol]:
    delivery_symbols: list[BinanceUsdmDeliverySymbol] = []
    for raw_symbol in exchange_info.get("symbols", []):
        symbol = BinanceUsdmDeliverySymbol.model_validate(raw_symbol)
        if symbol.contract_type in USDM_DELIVERY_CONTRACT_TYPES and symbol.status == "TRADING":
            delivery_symbols.append(symbol)
    return sorted(delivery_symbols, key=lambda item: item.symbol)


def find_binance_usdm_perpetual_symbol(
    pair: str,
    *,
    exchange_info: dict[str, Any] | None = None,
) -> BinanceUsdmPerpetualSymbol:
    exchange_info = exchange_info or fetch_binance_usdm_futures_exchange_info()
    normalized_pair, normalized_binance_symbol = normalize_usdm_perpetual_symbol(pair)
    perpetual_symbols = load_binance_usdm_perpetual_symbols(exchange_info)
    matching_symbols = [
        symbol
        for symbol in perpetual_symbols
        if symbol.display_symbol.upper() == normalized_pair
        or symbol.symbol.upper() == normalized_binance_symbol
        or symbol.pair.upper() == normalized_binance_symbol
    ]
    if not matching_symbols:
        raise ValueError(f"Binance USDM perpetual symbol {pair!r} was not found in exchangeInfo.")
    if len(matching_symbols) > 1:
        raise ValueError(
            f"Binance USDM perpetual symbol {pair!r} matched multiple contracts: "
            f"{[symbol.symbol for symbol in matching_symbols]!r}."
        )
    return matching_symbols[0]


def find_binance_usdm_delivery_symbol(
    contract: str,
    *,
    exchange_info: dict[str, Any] | None = None,
) -> BinanceUsdmDeliverySymbol:
    exchange_info = exchange_info or fetch_binance_usdm_futures_exchange_info()
    normalized_symbol = contract.strip().upper()
    delivery_symbols = load_binance_usdm_delivery_symbols(exchange_info)
    matching_symbols = [
        symbol
        for symbol in delivery_symbols
        if symbol.symbol.upper() == normalized_symbol
        or symbol.display_contract.upper() == normalized_symbol
    ]
    if not matching_symbols:
        raise ValueError(f"Binance USDM delivery symbol {contract!r} was not found.")
    if len(matching_symbols) > 1:
        raise ValueError(
            f"Binance USDM delivery symbol {contract!r} matched multiple contracts: "
            f"{[symbol.symbol for symbol in matching_symbols]!r}."
        )
    return matching_symbols[0]


__all__ = [
    "BinanceUsdmAssetInfo",
    "BinanceUsdmDeliverySymbol",
    "BinanceUsdmPerpetualSymbol",
    "BinanceUsdmSymbolFilter",
    "fetch_binance_usdm_futures_exchange_info",
    "find_binance_usdm_delivery_symbol",
    "find_binance_usdm_perpetual_symbol",
    "load_binance_usdm_asset_info",
    "load_binance_usdm_delivery_symbols",
    "load_binance_usdm_perpetual_symbols",
    "normalize_usdm_perpetual_symbol",
]
