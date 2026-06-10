from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from msm_portfolios.data_nodes import ASSET_IDENTIFIER, PortfoliosDataNode


@dataclass(frozen=True)
class PortfolioValuationRoute:
    portfolio_asset_identifier: str
    source_price_asset_identifier: str


class PortfolioValuationResolver:
    """In-memory valuation route from held portfolio assets to source price assets."""

    def __init__(self, routes: Sequence[PortfolioValuationRoute]) -> None:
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
            if (
                existing_portfolio_asset is not None
                and existing_portfolio_asset != portfolio_asset
            ):
                raise ValueError(
                    "Multiple portfolio assets were configured for source price asset "
                    f"{source_asset!r}: {existing_portfolio_asset!r}, {portfolio_asset!r}."
                )
            by_portfolio_asset[portfolio_asset] = source_asset
            by_source_asset[source_asset] = portfolio_asset

        self._source_by_portfolio_asset = by_portfolio_asset
        self._portfolio_by_source_asset = by_source_asset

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

    def required_price_asset_identifiers(
        self,
        portfolio_asset_identifiers: Sequence[str],
    ) -> list[str]:
        missing = [
            str(asset_identifier)
            for asset_identifier in portfolio_asset_identifiers
            if str(asset_identifier) not in self._source_by_portfolio_asset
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
            )
        )

    def build_valuation_price_frame(
        self,
        source_prices: pd.DataFrame,
    ) -> pd.DataFrame:
        if source_prices.empty:
            return source_prices
        if not isinstance(source_prices.index, pd.MultiIndex):
            return source_prices
        if ASSET_IDENTIFIER not in source_prices.index.names:
            return source_prices

        index_names = list(source_prices.index.names)
        flat = source_prices.reset_index()
        flat[ASSET_IDENTIFIER] = flat[ASSET_IDENTIFIER].map(
            lambda value: self._portfolio_by_source_asset.get(str(value))
        )
        flat = flat.dropna(subset=[ASSET_IDENTIFIER])
        if flat.empty:
            return source_prices.iloc[0:0]
        return flat.set_index(index_names).sort_index()


class ValuationMappedPortfoliosDataNode(PortfoliosDataNode):
    """PortfoliosDataNode with held-asset to price-asset valuation routing."""

    def set_valuation_resolver(
        self,
        valuation_resolver: PortfolioValuationResolver,
    ) -> "ValuationMappedPortfoliosDataNode":
        self._valuation_resolver = valuation_resolver
        return self

    def _valuation_resolver_or_none(self) -> PortfolioValuationResolver | None:
        return getattr(self, "_valuation_resolver", None)

    def _required_price_source_progress_values(self, update_statistics) -> list:
        valuation_resolver = self._valuation_resolver_or_none()
        if valuation_resolver is None:
            return super()._required_price_source_progress_values(update_statistics)

        portfolio_asset_identifiers = self._preflight_required_price_asset_identifiers()
        if not portfolio_asset_identifiers:
            raise ValueError(
                "ValuationMappedPortfoliosDataNode cannot derive the price-source "
                "update window without held portfolio assets."
            )
        source_price_asset_identifiers = valuation_resolver.required_price_asset_identifiers(
            portfolio_asset_identifiers
        )
        progress_values = [
            update_statistics.get_earliest_update_for_identity(asset_identifier)
            for asset_identifier in source_price_asset_identifiers
        ]
        return [value for value in progress_values if value is not None]

    def _interpolate_bars_index(
        self,
        new_index: pd.DatetimeIndex,
        unique_identifiers: list,
        index_freq: str,
        price_source,
    ):
        valuation_resolver = self._valuation_resolver_or_none()
        if valuation_resolver is None:
            return super()._interpolate_bars_index(
                new_index=new_index,
                unique_identifiers=unique_identifiers,
                index_freq=index_freq,
                price_source=price_source,
            )

        source_price_asset_identifiers = valuation_resolver.required_price_asset_identifiers(
            [str(asset_identifier) for asset_identifier in unique_identifiers]
        )
        raw_prices, interpolated_prices = super()._interpolate_bars_index(
            new_index=new_index,
            unique_identifiers=source_price_asset_identifiers,
            index_freq=index_freq,
            price_source=price_source,
        )
        return (
            valuation_resolver.build_valuation_price_frame(raw_prices),
            valuation_resolver.build_valuation_price_frame(interpolated_prices),
        )


__all__ = [
    "PortfolioValuationResolver",
    "PortfolioValuationRoute",
    "ValuationMappedPortfoliosDataNode",
]
