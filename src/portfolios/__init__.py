"""Market-cap portfolios from Binance asset categories (ADR 0008).

This package is a thin orchestration + adapter layer over the ms-markets portfolio engine
(``msm_portfolios``): it points the built-in ``MarketCap`` signal + ``PortfoliosDataNode`` at our
existing market-cap ``AssetCategory`` (universe) and our Binance bar DataNodes (prices), and publishes a
return-anchored market-cap series the signal consumes. See ``docs/adr/0008-*.md``.
"""

from __future__ import annotations

from .calendar import ensure_crypto_24_7_calendar
from .config import (
    DEFAULT_PORTFOLIO_FREQUENCY_ID,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    build_portfolio_unique_identifier,
)
from .flow import create_market_cap_portfolio_full
from .market_cap_series import BinanceMarketCap, BinanceMarketCapStorage
from .valuation import PortfolioValuationResolver, ValuationMappedPortfoliosDataNode

__all__ = [
    "BinanceMarketCap",
    "BinanceMarketCapStorage",
    "DEFAULT_PORTFOLIO_FREQUENCY_ID",
    "PORTFOLIO_CALENDAR_IDENTIFIER",
    "build_portfolio_unique_identifier",
    "create_market_cap_portfolio_full",
    "ensure_crypto_24_7_calendar",
    "PortfolioValuationResolver",
    "ValuationMappedPortfoliosDataNode",
]
