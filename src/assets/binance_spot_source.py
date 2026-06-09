from __future__ import annotations

from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, Field

from ..http_utils import fetch_json
from ..settings import BINANCE_SPOT_EXCHANGE_INFO_URL
from ..stablecoins import is_stablecoin_symbol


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


def normalize_spot_pair_symbol(pair: str) -> tuple[str, str]:
    normalized_pair = pair.strip().upper()
    normalized_binance_symbol = normalized_pair.replace("/", "")
    return normalized_pair, normalized_binance_symbol


def fetch_binance_spot_exchange_info(url: str = BINANCE_SPOT_EXCHANGE_INFO_URL) -> dict[str, Any]:
    return fetch_json(url, source_name="Binance exchangeInfo")


def load_binance_spot_symbols(exchange_info: dict[str, Any]) -> list[BinanceSpotSymbol]:
    spot_symbols: list[BinanceSpotSymbol] = []
    for raw_symbol in exchange_info.get("symbols", []):
        symbol = BinanceSpotSymbol.model_validate(raw_symbol)
        if symbol.has_spot_permission:
            spot_symbols.append(symbol)
    return sorted(spot_symbols, key=lambda item: item.symbol)


def find_binance_spot_symbol(
    pair: str,
    exchange_info: dict[str, Any] | None = None,
) -> BinanceSpotSymbol:
    exchange_info = exchange_info or fetch_binance_spot_exchange_info()
    normalized_pair, normalized_binance_symbol = normalize_spot_pair_symbol(pair)
    spot_symbols = load_binance_spot_symbols(exchange_info)

    matching_symbols = [
        symbol
        for symbol in spot_symbols
        if symbol.display_symbol.upper() == normalized_pair
        or symbol.symbol.upper() == normalized_binance_symbol
    ]
    if not matching_symbols:
        raise ValueError(f"Binance SPOT symbol {pair!r} was not found in exchangeInfo.")
    if len(matching_symbols) > 1:
        raise ValueError(
            f"Binance SPOT symbol {pair!r} matched multiple symbols: "
            f"{[symbol.symbol for symbol in matching_symbols]!r}."
        )

    return matching_symbols[0]


def select_top_market_cap_spot_symbols(
    spot_symbols: list[BinanceSpotSymbol],
    *,
    quote_asset: str,
    market_cap_rank_by_symbol: Mapping[str, int],
    exclude_stablecoins: bool = True,
) -> list[BinanceSpotSymbol]:
    target_quote_asset = quote_asset.upper()
    normalized_rank = {
        symbol.upper(): rank for symbol, rank in market_cap_rank_by_symbol.items()
    }
    selected_symbols = [
        symbol
        for symbol in spot_symbols
        if symbol.quote_asset.upper() == target_quote_asset
        and symbol.base_asset.upper() in normalized_rank
        and (
            not exclude_stablecoins
            or not is_stablecoin_symbol(symbol.base_asset)
        )
    ]
    selected_symbols.sort(key=lambda symbol: normalized_rank[symbol.base_asset.upper()])
    return selected_symbols


__all__ = [
    "BinanceSpotSymbol",
    "fetch_binance_spot_exchange_info",
    "find_binance_spot_symbol",
    "load_binance_spot_symbols",
    "normalize_spot_pair_symbol",
    "select_top_market_cap_spot_symbols",
]
