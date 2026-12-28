"""Identifiers and defaults for Binance market-cap portfolios (ADR 0008).

Single source of truth for the portfolio package, mirroring ``src/settings.py`` conventions. Keeps the
``BINANCE__…`` naming consistent with the market-cap asset categories
(``src/market_universe.py``) and appends a ``__PORTFOLIO`` suffix. A separate
``__INDEX`` identifier is only for the optional published index reference.
"""

from __future__ import annotations

import datetime as dt

# Default bar cadence used both for the market-cap series and the portfolio prices.
DEFAULT_PORTFOLIO_FREQUENCY_ID = "1d"

# Default execution + signal knobs (ms-markets defaults; surfaced here so they are tunable in one place).
DEFAULT_COMMISSION_FEE = 0.00018
DEFAULT_NUM_TOP_ASSETS = 100

# The cash a portfolio's ledger opens with when its configuration names none, in its quote Asset.
# The rebalance sizes in it; the published values are the NAV over it, so every portfolio starts at 1.
DEFAULT_INITIAL_NAV = 1_000_000.0

# Where this connector's private portfolio inputs (calendar events, marks) start. It is one fixed
# time, not each portfolio's signal, because the rows of a calendar or an Asset are shared by every
# portfolio. It is also the earliest rebalance ms-markets makes.
PORTFOLIO_HISTORY_START = dt.datetime(2018, 1, 1, tzinfo=dt.timezone.utc)

# Crypto trades continuously; the rebalance calendar + portfolio calendar are 24/7.
PORTFOLIO_CALENDAR_SOURCE = "24/7"
PORTFOLIO_CALENDAR_IDENTIFIER = "CRYPTO_24_7"
PORTFOLIO_CALENDAR_DISPLAY_NAME = "Crypto 24/7"

# Optional ms-markets Index reference: portfolios may be published under an index-like
# observable, but portfolio weights/values are keyed by Portfolio.unique_identifier.
PORTFOLIO_INDEX_TYPE = "portfolio"

# Authored identifier of the project-owned market-cap series MetaTable (consumed by the MarketCap
# signal as its ``market_cap_time_series``). The storage class derives its active namespaced logical
# identifier from this base.
MARKET_CAP_SERIES_IDENTIFIER = "BinanceMarketCapTS"


def build_portfolio_unique_identifier(asset_category_unique_identifier: str) -> str:
    """``BINANCE__TOP_100_MCAP`` -> ``BINANCE__TOP_100_MCAP__PORTFOLIO``."""

    return f"{asset_category_unique_identifier}__PORTFOLIO"


def build_published_index_unique_identifier(asset_category_unique_identifier: str) -> str:
    """``…_MCAP`` -> ``…_MCAP__INDEX`` for the optional published index reference."""

    return f"{asset_category_unique_identifier}__INDEX"


def build_portfolio_index_unique_identifier(asset_category_unique_identifier: str) -> str:
    """Backward-compatible alias for the optional published index identifier."""

    return build_published_index_unique_identifier(asset_category_unique_identifier)


__all__ = [
    "DEFAULT_COMMISSION_FEE",
    "DEFAULT_INITIAL_NAV",
    "DEFAULT_NUM_TOP_ASSETS",
    "DEFAULT_PORTFOLIO_FREQUENCY_ID",
    "MARKET_CAP_SERIES_IDENTIFIER",
    "PORTFOLIO_CALENDAR_DISPLAY_NAME",
    "PORTFOLIO_CALENDAR_IDENTIFIER",
    "PORTFOLIO_CALENDAR_SOURCE",
    "PORTFOLIO_HISTORY_START",
    "PORTFOLIO_INDEX_TYPE",
    "build_published_index_unique_identifier",
    "build_portfolio_index_unique_identifier",
    "build_portfolio_unique_identifier",
]
