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

    def required_source_asset_identifiers(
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

    def build_portfolio_valuation_frame(
        self,
        source_valuations: pd.DataFrame,
    ) -> pd.DataFrame:
        if source_valuations.empty:
            return source_valuations
        if not isinstance(source_valuations.index, pd.MultiIndex):
            return source_valuations
        if ASSET_IDENTIFIER not in source_valuations.index.names:
            return source_valuations

        index_names = list(source_valuations.index.names)
        flat = source_valuations.reset_index()
        flat[ASSET_IDENTIFIER] = flat[ASSET_IDENTIFIER].map(
            lambda value: self._portfolio_by_source_asset.get(str(value))
        )
        flat = flat.dropna(subset=[ASSET_IDENTIFIER])
        if flat.empty:
            return source_valuations.iloc[0:0]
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

    def _required_valuation_source_progress_values(self, update_statistics) -> list:
        valuation_resolver = self._valuation_resolver_or_none()
        if valuation_resolver is None:
            return super()._required_valuation_source_progress_values(update_statistics)

        portfolio_asset_identifiers = self._preflight_required_valuation_asset_identifiers()
        if not portfolio_asset_identifiers:
            raise ValueError(
                "ValuationMappedPortfoliosDataNode cannot derive the valuation-source "
                "update window without held portfolio assets."
            )
        source_asset_identifiers = valuation_resolver.required_source_asset_identifiers(
            portfolio_asset_identifiers
        )
        progress_values = [
            update_statistics.get_earliest_update_for_identity(asset_identifier)
            for asset_identifier in source_asset_identifiers
        ]
        return [value for value in progress_values if value is not None]

    def _align_valuation_source_to_index(
        self,
        new_index: pd.DatetimeIndex,
        unique_identifiers: list,
        index_freq: str,
        valuation_source,
    ):
        valuation_resolver = self._valuation_resolver_or_none()
        if valuation_resolver is None:
            return super()._align_valuation_source_to_index(
                new_index=new_index,
                unique_identifiers=unique_identifiers,
                index_freq=index_freq,
                valuation_source=valuation_source,
            )

        source_asset_identifiers = valuation_resolver.required_source_asset_identifiers(
            [str(asset_identifier) for asset_identifier in unique_identifiers]
        )
        raw_valuations, aligned_valuations = super()._align_valuation_source_to_index(
            new_index=new_index,
            unique_identifiers=source_asset_identifiers,
            index_freq=index_freq,
            valuation_source=valuation_source,
        )
        return (
            valuation_resolver.build_portfolio_valuation_frame(raw_valuations),
            valuation_resolver.build_portfolio_valuation_frame(aligned_valuations),
        )


__all__ = [
    "PortfolioValuationResolver",
    "PortfolioValuationRoute",
    "ValuationMappedPortfoliosDataNode",
]
