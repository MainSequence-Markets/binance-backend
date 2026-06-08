"""Identifiers and defaults for Binance market-cap portfolios (ADR 0008).

Single source of truth for the portfolio package, mirroring ``src/settings.py`` conventions. Keeps the
``BINANCE__…`` naming consistent with the market-cap asset categories
(``src/market_universe.py``) and appends a ``__PORTFOLIO`` / ``__INDEX`` suffix.
"""

from __future__ import annotations

# Default bar cadence used both for the market-cap series and the portfolio prices.
DEFAULT_PORTFOLIO_FREQUENCY_ID = "1d"

# Default execution + signal knobs (ms-markets defaults; surfaced here so they are tunable in one place).
DEFAULT_COMMISSION_FEE = 0.00018
DEFAULT_NUM_TOP_ASSETS = 100

# Crypto trades continuously; the rebalance calendar + portfolio calendar are 24/7.
PORTFOLIO_CALENDAR_SOURCE = "24/7"
PORTFOLIO_CALENDAR_IDENTIFIER = "CRYPTO_24_7"
PORTFOLIO_CALENDAR_DISPLAY_NAME = "Crypto 24/7"

# ms-markets Index machinery: portfolios are published under an Index of this type.
PORTFOLIO_INDEX_TYPE = "portfolio"

# Logical identifier of the project-owned market-cap series MetaTable (consumed by the MarketCap signal
# as its ``market_cap_time_series``). Must match ``BinanceMarketCapStorage.__metatable_identifier__``.
MARKET_CAP_SERIES_IDENTIFIER = "BinanceMarketCapTS"


def build_portfolio_unique_identifier(asset_category_unique_identifier: str) -> str:
    """``BINANCE__TOP_100_MCAP_SPOT__USDT`` -> ``BINANCE__TOP_100_MCAP_SPOT__USDT__PORTFOLIO``."""

    return f"{asset_category_unique_identifier}__PORTFOLIO"


def build_portfolio_index_unique_identifier(asset_category_unique_identifier: str) -> str:
    """``…__USDT`` -> ``…__USDT__INDEX`` (the ms-markets Index the portfolio is published under)."""

    return f"{asset_category_unique_identifier}__INDEX"


__all__ = [
    "DEFAULT_COMMISSION_FEE",
    "DEFAULT_NUM_TOP_ASSETS",
    "DEFAULT_PORTFOLIO_FREQUENCY_ID",
    "MARKET_CAP_SERIES_IDENTIFIER",
    "PORTFOLIO_CALENDAR_DISPLAY_NAME",
    "PORTFOLIO_CALENDAR_IDENTIFIER",
    "PORTFOLIO_CALENDAR_SOURCE",
    "PORTFOLIO_INDEX_TYPE",
    "build_portfolio_index_unique_identifier",
    "build_portfolio_unique_identifier",
]
