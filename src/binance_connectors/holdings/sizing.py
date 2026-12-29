"""The sizing rule: an account's exposures turned into target units (ADR 0023).

ms-markets stores an account target as exposure, a share of the account's NAV per portfolio (no
amount since its ADR 0061), and reads no price (ms-markets ADR 0054). This module is the only place in the
connector that prices a target. It is a pure function of the exposure rows, Binance's equity, the
portfolio weights, the latest trades and the ``fractionable`` flags, so it runs without Binance or
Markets.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ms_markets_connectors.services import sizing as _shared_sizing
from ms_markets_connectors.services.sizing import (
    FRACTIONAL_DECIMALS,
    PORTFOLIO_REBALANCE_PENDING,
    AssetTerms,
    Exposure,
    FundAllocationError,
    PortfolioRebalancePending,
    _position,  # noqa: F401
    size_units,
)

from binance_connectors.provider_identity import VENUE

# Fallback for generic asset terms without exchange filters.


def exposure_size(exposure: Exposure, *, equity: float | None) -> float:
    return _shared_sizing.exposure_size(exposure, equity=equity, venue=VENUE)


def _terms(assets: Mapping[str, AssetTerms], identifier: str) -> AssetTerms:
    return _shared_sizing._terms(assets, identifier, venue=VENUE)


def size_targets(
    exposures: Sequence[Exposure],
    *,
    equity: float | None,
    weights: Mapping[str, Mapping[str, float]],
    assets: Mapping[str, AssetTerms],
) -> list[dict[str, Any]]:
    from binance_connectors.settings import QUOTE

    return _shared_sizing.size_targets(
        exposures, equity=equity, weights=weights, assets=assets, venue=VENUE, cash_identifier=QUOTE
    )


__all__ = [
    "FRACTIONAL_DECIMALS",
    "AssetTerms",
    "Exposure",
    "FundAllocationError",
    "PORTFOLIO_REBALANCE_PENDING",
    "PortfolioRebalancePending",
    "exposure_size",
    "size_targets",
    "size_units",
]
