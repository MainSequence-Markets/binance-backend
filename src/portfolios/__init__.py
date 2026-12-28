"""Market-cap portfolios from Binance asset categories (ADR 0008).

This package is a thin orchestration + adapter layer over the ms-markets portfolio engine
(``msm_portfolios``): it points the built-in ``MarketCap`` signal and the portfolio engine at our
existing market-cap ``AssetCategory`` (universe) and our Binance bar DataNodes (prices), and publishes a
return-anchored market-cap series the signal consumes. See ``docs/adr/0008-*.md``.
"""

from __future__ import annotations

from .accounting import (
    BinanceUsdmVariationMarginCashFlowModel,
    BinanceUsdmVariationMarginValuationModel,
    build_usdm_instrument_execution_specs,
)
from .calendar import ensure_crypto_24_7_calendar
from .config import (
    DEFAULT_PORTFOLIO_FREQUENCY_ID,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    build_portfolio_unique_identifier,
)
from .exposure import (
    BinancePortfolioExposureMapping,
    resolve_usdm_perpetual_exposure_mappings,
)
from .exposure_signal import (
    BinancePortfolioExposureSignal,
    BinancePortfolioExposureSignalConfig,
    build_portfolio_exposure_signal,
)
from .flow import create_market_cap_portfolio_full
from .market_cap_series import BinanceMarketCap, BinanceMarketCapStorage
from .marks import (
    BinancePortfolioMarkConfig,
    BinancePortfolioMarks,
    BinancePortfolioMarkStorage,
    portfolio_mark_source_revision,
)
from .prices import BinanceHeldAssetPrices, BinanceHeldAssetPricesConfig
from .valuation import PortfolioValuationResolver

__all__ = [
    "BinanceHeldAssetPrices",
    "BinanceHeldAssetPricesConfig",
    "BinanceMarketCap",
    "BinanceMarketCapStorage",
    "BinancePortfolioExposureMapping",
    "BinancePortfolioExposureSignal",
    "BinancePortfolioExposureSignalConfig",
    "BinancePortfolioMarkConfig",
    "BinancePortfolioMarks",
    "BinancePortfolioMarkStorage",
    "BinanceUsdmVariationMarginCashFlowModel",
    "BinanceUsdmVariationMarginValuationModel",
    "DEFAULT_PORTFOLIO_FREQUENCY_ID",
    "PORTFOLIO_CALENDAR_IDENTIFIER",
    "build_portfolio_exposure_signal",
    "build_usdm_instrument_execution_specs",
    "build_portfolio_unique_identifier",
    "create_market_cap_portfolio_full",
    "ensure_crypto_24_7_calendar",
    "portfolio_mark_source_revision",
    "PortfolioValuationResolver",
    "resolve_usdm_perpetual_exposure_mappings",
]
