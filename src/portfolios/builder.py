"""Build a market-cap-weighted portfolio from a Binance market-cap AssetCategory (ADR 0008 §4).

Orchestration only — the weights (ms-markets ``MarketCap`` signal), execution (``ImmediateSignal``) and
NAV (``PortfoliosDataNode``) are reused unchanged from ``msm_portfolios``. This module:

1. resolves the universe (the category's member assets) and the per-asset supply anchor,
2. publishes the return-anchored market-cap series (``BinanceMarketCap``),
3. configures + runs the ``MarketCap`` signal + ``PortfoliosDataNode``,
4. persists the portfolio identity via ``Portfolio.upsert`` and links the produced DataNode uids.

Heavy ms-markets imports are deferred into ``build_market_cap_portfolio`` so this module imports
offline; the actual run needs auth + the migrated portfolio/market-cap tables.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..settings import BINANCE_FUTURES_UID_SUFFIX, BINANCE_UID_SUFFIX
from .config import (
    DEFAULT_COMMISSION_FEE,
    DEFAULT_NUM_TOP_ASSETS,
    DEFAULT_PORTFOLIO_FREQUENCY_ID,
    MARKET_CAP_SERIES_IDENTIFIER,
    PORTFOLIO_CALENDAR_DISPLAY_NAME,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    PORTFOLIO_CALENDAR_SOURCE,
    PORTFOLIO_INDEX_TYPE,
    build_portfolio_index_unique_identifier,
    build_portfolio_unique_identifier,
)
from .market_cap_series import BinanceMarketCap
from .prices import resolve_bars_table_uid


@dataclass(frozen=True)
class PortfolioBuildResult:
    asset_category_unique_identifier: str
    portfolio_unique_identifier: str
    portfolio_uid: str
    asset_count: int
    frequency_id: str


def _base_symbol(asset_unique_identifier: str) -> str:
    """``BTC/USDT__BINANCE`` -> ``BTC`` (the base currency the market cap belongs to)."""

    core = asset_unique_identifier
    for suffix in (BINANCE_FUTURES_UID_SUFFIX, BINANCE_UID_SUFFIX):
        if core.endswith(suffix):
            core = core[: -len(suffix)]
            break
    return core.split("/", 1)[0].upper()


def _build_supply_map(asset_identifiers: Sequence[str], top_n: int) -> dict[str, float]:
    """``asset unique_identifier -> last-observed circulating supply`` (the ``S_last`` anchor).

    Supply is per *currency* (``BTC``); a universe asset is a *pair* (``BTC/USDT__BINANCE``), so we map
    each pair to its base currency's current circulating supply from the market-cap extractor.
    """

    from ..extractors.market_cap import get_market_cap_entries

    supply_by_symbol = {
        entry.symbol.upper(): float(entry.circulating_supply)
        for entry in get_market_cap_entries(top_n=max(top_n, len(asset_identifiers)))
        if entry.circulating_supply
    }
    supply_map: dict[str, float] = {}
    for asset_identifier in asset_identifiers:
        supply = supply_by_symbol.get(_base_symbol(asset_identifier))
        if supply:
            supply_map[asset_identifier] = supply
    return supply_map


class _ProjectPortfolioResolver:
    """Minimal portfolio resolver for ``PortfoliosDataNode.set_portfolio_configuration``.

    The engine asks the resolver to map a configuration hash to a ``(portfolio, portfolio_index)`` pair;
    we pre-create both and hand them back. NOTE (live-verify): mirror the example's resolver interface
    (``get_or_create_from_configuration_hash``) against the installed ``msm_portfolios``.
    """

    def __init__(self, *, portfolio, portfolio_index) -> None:
        self._portfolio = portfolio
        self._portfolio_index = portfolio_index

    def get_or_create_from_configuration_hash(self, *_args, **_kwargs):
        return self._portfolio, self._portfolio_index


def build_market_cap_portfolio(
    asset_category_unique_identifier: str,
    *,
    frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    num_top_assets: int = DEFAULT_NUM_TOP_ASSETS,
    commission_fee: float = DEFAULT_COMMISSION_FEE,
    namespace: str | None = None,
    asset_identifiers: Sequence[str] | None = None,
) -> PortfolioBuildResult:
    """Build + run + persist a market-cap portfolio for one Binance market-cap category.

    ``asset_identifiers`` may be supplied by the caller (e.g. the ``portfolio mkcap`` flow, which
    resolves the universe class-agnostically for spot or USD-M futures). When omitted, the spot category
    resolver is used.
    """

    from msm.api.calendars import Calendar
    from msm.api.indices import Index, IndexType
    from msm.api.portfolios import Portfolio
    from msm_portfolios.configuration import (
        AssetsConfiguration,
        BacktestingWeightsConfig,
        MarketsTimeSeries,
        PortfolioBuildConfiguration,
        PortfolioConfiguration,
        PortfolioExecutionConfiguration,
        PortfolioMarketsConfig,
        PricesConfiguration,
    )
    from msm_portfolios.contrib.signals.market_cap import MarketCap, MarketCapConfig
    from msm_portfolios.data_nodes import PortfoliosDataNode
    from msm_portfolios.enums import PriceTypeNames
    from msm_portfolios.rebalance_strategy import ImmediateSignal

    from ..assets.binance_spot_scope import resolve_spot_assets_from_category_unique_identifier

    # 1. Universe + supply anchor -----------------------------------------------------------------
    if asset_identifiers is None:
        assets = resolve_spot_assets_from_category_unique_identifier(asset_category_unique_identifier)
        asset_identifiers = [str(a.unique_identifier) for a in assets]
    asset_identifiers = [str(a) for a in asset_identifiers]
    if not asset_identifiers:
        raise ValueError(f"AssetCategory {asset_category_unique_identifier!r} resolved to no assets.")
    supply_map: Mapping[str, float] = _build_supply_map(asset_identifiers, num_top_assets)

    # 2. Price source (our bars) + return-anchored market-cap series ------------------------------
    bars_table_uid = resolve_bars_table_uid(frequency_id)

    market_cap_node = BinanceMarketCap(
        bars_table_uid=bars_table_uid,
        asset_identifiers=asset_identifiers,
        supply_map=supply_map,
        namespace=namespace,
    )
    # Publish the market-cap series before the signal reads it (bars are its dependency, run first).
    market_cap_node.run(debug_mode=True, update_tree=True, force_update=True)

    # 3. ms-markets config: assets + prices + market-cap signal + rebalance -----------------------
    assets_configuration = AssetsConfiguration(
        assets_category_unique_id=asset_category_unique_identifier,
        asset_list=asset_identifiers,
        price_type=PriceTypeNames.CLOSE,
        prices_configuration=PricesConfiguration(
            upsample_frequency_id=frequency_id,
            intraday_bar_interpolation_rule="ffill",
            source_time_index_meta_table_uid=bars_table_uid,
        ),
    )
    signal = MarketCap.from_signal_configuration(
        MarketCapConfig(
            signal_assets_configuration=assets_configuration,
            market_cap_time_series=MarketsTimeSeries(unique_identifier=MARKET_CAP_SERIES_IDENTIFIER),
            volatility_control_configuration=None,
            num_top_assets=num_top_assets,
        ),
        namespace=namespace,
    )
    rebalancer = ImmediateSignal(calendar_key=PORTFOLIO_CALENDAR_IDENTIFIER)

    portfolio_configuration = PortfolioConfiguration(
        portfolio_build_configuration=PortfolioBuildConfiguration(
            assets_configuration=assets_configuration,
            portfolio_prices_frequency=frequency_id,
            execution_configuration=PortfolioExecutionConfiguration(commission_fee=commission_fee),
            backtesting_weights_configuration=BacktestingWeightsConfig(
                signal_weights_instance=signal,
                rebalance_strategy_instance=rebalancer,
            ),
        ),
        portfolio_markets_configuration=PortfolioMarketsConfig(
            portfolio_name=f"Market-cap weighted — {asset_category_unique_identifier}",
        ),
    )

    # 4. Identity (calendar + index + portfolio), then run, then link the produced node uids ------
    today = dt.date.today()
    calendar = Calendar.create_from_pandas_calendar(
        source_identifier=PORTFOLIO_CALENDAR_SOURCE,
        unique_identifier=PORTFOLIO_CALENDAR_IDENTIFIER,
        display_name=PORTFOLIO_CALENDAR_DISPLAY_NAME,
        valid_from=dt.date(2017, 1, 1),
        valid_to=dt.date(today.year + 10, 1, 1),
    )
    IndexType.upsert(index_type=PORTFOLIO_INDEX_TYPE, display_name="Portfolio", description="Portfolio index.")
    portfolio_index = Index.upsert(
        unique_identifier=build_portfolio_index_unique_identifier(asset_category_unique_identifier),
        index_type=PORTFOLIO_INDEX_TYPE,
        display_name=f"Market-cap index — {asset_category_unique_identifier}",
    )
    portfolio_unique_identifier = build_portfolio_unique_identifier(asset_category_unique_identifier)
    portfolio = Portfolio.upsert(
        unique_identifier=portfolio_unique_identifier,
        calendar_uid=calendar.uid,
        calendar_name=calendar.unique_identifier,
        portfolio_index_uid=portfolio_index.uid,
    )

    portfolio_values_node = PortfoliosDataNode(namespace=namespace).set_portfolio_configuration(
        portfolio_configuration,
        portfolio_resolver=_ProjectPortfolioResolver(portfolio=portfolio, portfolio_index=portfolio_index),
        portfolio_description=f"Return-anchored market-cap portfolio for {asset_category_unique_identifier}.",
    )
    portfolio_values_node.run(debug_mode=True, update_tree=True, force_update=True)

    # Link the produced data nodes back onto the portfolio identity (phase 2 upsert).
    Portfolio.upsert(
        unique_identifier=portfolio_unique_identifier,
        calendar_uid=calendar.uid,
        calendar_name=calendar.unique_identifier,
        portfolio_index_uid=portfolio_index.uid,
        signal_weights_data_node_uid=str(signal.data_node_update.uid),
        portfolio_weights_data_node_uid=str(
            portfolio_values_node._canonical_portfolio_weights_node().data_node_update.uid
        ),
        portfolio_data_node_uid=str(portfolio_values_node.data_node_update.uid),
    )

    return PortfolioBuildResult(
        asset_category_unique_identifier=asset_category_unique_identifier,
        portfolio_unique_identifier=portfolio_unique_identifier,
        portfolio_uid=str(portfolio.uid),
        asset_count=len(asset_identifiers),
        frequency_id=frequency_id,
    )


__all__ = ["PortfolioBuildResult", "build_market_cap_portfolio"]
