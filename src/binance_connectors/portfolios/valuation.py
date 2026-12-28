"""Which Binance instrument prices each Asset a portfolio holds."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PortfolioValuationRoute:
    portfolio_asset_identifier: str
    source_price_asset_identifier: str


class PortfolioValuationResolver:
    """In-memory valuation route from held portfolio assets to source price assets."""

    def __init__(
        self,
        routes: Sequence[PortfolioValuationRoute],
        *,
        quote_asset_identifier: str | None = None,
    ) -> None:
        if not routes:
            raise ValueError("PortfolioValuationResolver requires at least one route.")

        by_portfolio_asset: dict[str, str] = {}
        by_source_asset: dict[str, str] = {}
        for route in routes:
            portfolio_asset = str(route.portfolio_asset_identifier)
            source_asset = str(route.source_price_asset_identifier)
            existing_source = by_portfolio_asset.get(portfolio_asset)
            if existing_source is not None and existing_source != source_asset:
                raise ValueError(
                    "Multiple source price assets were configured for portfolio asset "
                    f"{portfolio_asset!r}: {existing_source!r}, {source_asset!r}."
                )
            existing_portfolio_asset = by_source_asset.get(source_asset)
            if existing_portfolio_asset is not None and existing_portfolio_asset != portfolio_asset:
                raise ValueError(
                    "Multiple portfolio assets were configured for source price asset "
                    f"{source_asset!r}: {existing_portfolio_asset!r}, {portfolio_asset!r}."
                )
            by_portfolio_asset[portfolio_asset] = source_asset
            by_source_asset[source_asset] = portfolio_asset

        self._source_by_portfolio_asset = by_portfolio_asset
        self._quote_asset_identifier = (
            str(quote_asset_identifier) if quote_asset_identifier is not None else None
        )

    @property
    def price_asset_by_held_asset(self) -> dict[str, str]:
        """Held Asset to the instrument that prices it; the quote Asset has none."""

        return dict(self._source_by_portfolio_asset)

    @classmethod
    def from_bindings(cls, bindings: Sequence[Any]) -> "PortfolioValuationResolver":
        return cls(
            [
                PortfolioValuationRoute(
                    portfolio_asset_identifier=str(binding.unique_identifier),
                    source_price_asset_identifier=str(binding.asset_identifier),
                )
                for binding in bindings
            ]
        )

    @classmethod
    def from_base_currency_assets(
        cls,
        base_asset_identifiers: Sequence[str],
        *,
        quote_asset_identifier: str,
        current_asset_identifiers: Sequence[str] | None = None,
    ) -> "PortfolioValuationResolver":
        """Resolve the direct Binance BASE/QUOTE spot Asset that prices each base Asset.

        ``current_asset_identifiers`` are the Assets the portfolio trades into now (every base
        Asset by default); their pairs must be trading. An Asset the signal has already left only
        needs its pair registered: its stored prices value the history that held it.
        """
        from ..assets.binance_asset_characteristics import (
            load_binance_asset_characteristics_lookup,
        )
        from ..assets.binance_spot import build_spot_pair_unique_identifier
        from ..assets.msm_asset_registry import query_msm_assets_by_unique_identifier

        quote_identifier = str(quote_asset_identifier)
        quote_symbol = quote_identifier.split("__", 1)[0]
        bases = sorted({str(value) for value in base_asset_identifiers})
        current = (
            set(bases)
            if current_asset_identifiers is None
            else {str(value) for value in current_asset_identifiers}
        )
        pair_by_base = {
            base: build_spot_pair_unique_identifier(base.split("__", 1)[0], quote_symbol)
            for base in bases
            if base != quote_identifier
        }
        pairs = list(pair_by_base.values())
        registered = query_msm_assets_by_unique_identifier(pairs)
        characteristics = load_binance_asset_characteristics_lookup(
            asset_unique_identifiers=pairs
        ).by_asset_unique_identifier
        blockers: list[str] = []
        routes: list[PortfolioValuationRoute] = []
        for base, pair in pair_by_base.items():
            asset = registered.get(pair)
            details = characteristics.get(pair)
            if asset is None or str(getattr(asset, "asset_type", "")) != "currency_spot":
                blockers.append(f"missing direct spot Asset {pair}")
                continue
            if (
                details is None
                or details.base_asset_unique_identifier != base
                or details.quote_asset_unique_identifier != quote_identifier
            ):
                blockers.append(f"inconsistent direct spot Asset {pair}")
                continue
            if base in current and (
                str(details.status or "").upper() != "TRADING"
                or details.is_spot_trading_allowed is False
            ):
                blockers.append(f"inactive direct spot Asset {pair}")
                continue
            routes.append(
                PortfolioValuationRoute(
                    portfolio_asset_identifier=base,
                    source_price_asset_identifier=pair,
                )
            )
        if blockers:
            raise ValueError("Portfolio valuation routes are blocked: " + "; ".join(blockers))
        if not routes:
            raise ValueError(
                "A portfolio containing only the valuation quote Asset has no external "
                "valuation clock and is not supported."
            )
        return cls(routes, quote_asset_identifier=quote_identifier)

    def required_source_asset_identifiers(
        self,
        portfolio_asset_identifiers: Sequence[str],
    ) -> list[str]:
        missing = [
            str(asset_identifier)
            for asset_identifier in portfolio_asset_identifiers
            if str(asset_identifier) != self._quote_asset_identifier
            and str(asset_identifier) not in self._source_by_portfolio_asset
        ]
        if missing:
            raise ValueError(
                "Portfolio valuation resolver is missing price routes for held assets: "
                f"{missing!r}."
            )
        return list(
            dict.fromkeys(
                self._source_by_portfolio_asset[str(asset_identifier)]
                for asset_identifier in portfolio_asset_identifiers
                if str(asset_identifier) != self._quote_asset_identifier
            )
        )


__all__ = ["PortfolioValuationResolver", "PortfolioValuationRoute"]
