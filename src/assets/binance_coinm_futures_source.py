from __future__ import annotations

import datetime as dt
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..http_utils import fetch_json
from ..settings import (
    BINANCE_COINM_FUTURES_EXCHANGE_INFO_URL,
    COINM_DELIVERY_CONTRACT_TYPES,
    COINM_PERPETUAL_CONTRACT_TYPE,
)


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


def _timestamp_ms_to_utc(timestamp_ms: int | None) -> dt.datetime | None:
    if timestamp_ms is None:
        return None
    return dt.datetime.fromtimestamp(timestamp_ms / 1000, tz=dt.timezone.utc)


def fetch_binance_coinm_futures_exchange_info(
    url: str = BINANCE_COINM_FUTURES_EXCHANGE_INFO_URL,
) -> dict[str, Any]:
    return fetch_json(url, source_name="Binance COIN-M exchangeInfo")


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


def find_binance_coinm_symbol(
    contract: str,
    *,
    exchange_info: dict[str, Any] | None = None,
) -> BinanceCoinmSymbol:
    exchange_info = exchange_info or fetch_binance_coinm_futures_exchange_info()
    normalized_symbol = contract.strip().upper()
    symbols = load_binance_coinm_symbols(exchange_info)
    matching_symbols = [
        symbol
        for symbol in symbols
        if symbol.symbol.upper() == normalized_symbol
        or symbol.display_contract.upper() == normalized_symbol
    ]
    if not matching_symbols:
        raise ValueError(f"Binance COIN-M symbol {contract!r} was not found.")
    if len(matching_symbols) > 1:
        raise ValueError(
            f"Binance COIN-M symbol {contract!r} matched multiple contracts: "
            f"{[symbol.symbol for symbol in matching_symbols]!r}."
        )
    return matching_symbols[0]


__all__ = [
    "BinanceCoinmSymbol",
    "fetch_binance_coinm_futures_exchange_info",
    "find_binance_coinm_symbol",
    "load_binance_coinm_symbols",
]
