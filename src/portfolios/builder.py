"""Build a market-cap-weighted portfolio from a Binance market-cap AssetCategory (ADR 0008 §4).

Orchestration only — the weights (ms-markets ``MarketCap`` signal), execution (``ImmediateSignal``)
and the ledger that gives the NAV are reused unchanged from ``msm_portfolios``. This module:

1. resolves the universe (the category's member assets) and the per-asset supply anchor,
2. updates the source bars, and starts the signal once every asset has a price,
3. configures the return-anchored market-cap series (``BinanceMarketCap``), the ``MarketCap``
   signal over it, the prices and the ledger,
4. runs that graph with ms-markets' ``run_portfolio``, which publishes the portfolio's weights and
   values (docs/adr/0024).

Heavy ms-markets imports are deferred into ``build_market_cap_portfolio`` so this module imports
offline; the actual run needs auth + the migrated portfolio/market-cap tables.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Callable

import pandas as pd
from pydantic import BaseModel, ConfigDict

from ..binance_raw_locations import normalize_frequency_id
from ..data_nodes import BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode
from ..settings import BINANCE_FUTURES_UID_SUFFIX
from .calendar import ensure_crypto_24_7_calendar, link_assets_to_crypto_24_7_calendar
from .config import (
    DEFAULT_COMMISSION_FEE,
    DEFAULT_INITIAL_NAV,
    DEFAULT_NUM_TOP_ASSETS,
    DEFAULT_PORTFOLIO_FREQUENCY_ID,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    PORTFOLIO_HISTORY_START,
    PORTFOLIO_INDEX_TYPE,
    build_portfolio_unique_identifier,
    build_published_index_unique_identifier,
)
from .execution import ConfigurationPortfolio, portfolio_calendar_events
from .market_cap_series import (
    BinanceMarketCap,
    BinanceMarketCapStorage,
)
from .prices import build_held_asset_prices
from .valuation import PortfolioValuationResolver

EmitFn = Callable[[str], None]


@dataclass(frozen=True)
class PortfolioBuildResult:
    asset_category_unique_identifier: str
    portfolio_unique_identifier: str
    portfolio_uid: str
    asset_count: int
    frequency_id: str


class PortfolioMarketCapAssetBinding(BaseModel):
    """Portfolio held asset plus source-price and market-cap references.

    ``asset_identifier`` is the persisted source price asset, for example
    ``BTC/USDT__BINANCE``. ``unique_identifier`` is the asset the portfolio
    holds and the signal writes, for example ``BTC__BINANCE`` for spot and the
    futures contract identifier for futures.
    """

    model_config = ConfigDict(frozen=True)

    asset_identifier: str
    unique_identifier: str
    base_asset_unique_identifier: str
    quote_asset_unique_identifier: str
    spot_reference_asset_unique_identifier: str


class MarketCapSignalAsset(BaseModel):
    """Held portfolio asset for MarketCap signal output."""

    model_config = ConfigDict(frozen=True)

    asset_identifier: str
    spot_reference_asset_unique_identifier: str


def normalize_market_cap_portfolio_frequency(frequency_id: str) -> str:
    """Normalize and validate the frequency supported by the current market-cap portfolio path."""

    normalized = normalize_frequency_id(frequency_id)
    if normalized != DEFAULT_PORTFOLIO_FREQUENCY_ID:
        raise ValueError(
            "The market-cap portfolio workflow currently supports only "
            f"{DEFAULT_PORTFOLIO_FREQUENCY_ID!r}. BinanceMarketCapStorage is daily, so "
            f"frequency_id={frequency_id!r} would mix a {normalized!r} price source with "
            "daily market-cap storage."
        )
    return normalized


def _currency_symbol(asset_unique_identifier: str) -> str:
    symbol = str(asset_unique_identifier).split("__", 1)[0].strip().upper()
    if not symbol:
        raise ValueError(f"Cannot resolve currency symbol from {asset_unique_identifier!r}.")
    return symbol


def _quote_symbol(quote_asset: str) -> str:
    symbol = str(quote_asset).split("__", 1)[0].strip().upper()
    if not symbol:
        raise ValueError("quote_asset must not be empty.")
    return symbol


def _is_spot_pair_identifier(asset_unique_identifier: str) -> bool:
    left = str(asset_unique_identifier).split("__", 1)[0]
    return "/" in left


def _source_price_asset_identifiers_for_market_cap_assets(
    asset_identifiers: Sequence[str],
    *,
    quote_asset: str,
) -> list[str]:
    """Resolve held/base market-cap assets to the Binance spot pairs used for valuation."""

    from ..assets.binance_spot import build_spot_pair_unique_identifier

    quote_symbol = _quote_symbol(quote_asset)
    source_identifiers: list[str] = []
    for asset_identifier in asset_identifiers:
        normalized_identifier = str(asset_identifier)
        if _is_spot_pair_identifier(normalized_identifier) or normalized_identifier.endswith(
            BINANCE_FUTURES_UID_SUFFIX
        ):
            source_identifiers.append(normalized_identifier)
            continue

        source_identifiers.append(
            build_spot_pair_unique_identifier(
                _currency_symbol(normalized_identifier),
                quote_symbol,
            )
        )
    return list(dict.fromkeys(source_identifiers))


def _build_supply_map(
    market_cap_asset_identifiers: Sequence[str],
    top_n: int,
) -> dict[str, float]:
    """``market-cap asset identifier -> last-observed circulating supply`` (the ``S_last`` anchor).

    Supply is per *currency* (``BTC``), so the keys are Binance currency assets
    used by ms-markets market-cap reads (``BTC__BINANCE``).
    """

    from ..extractors.market_cap import get_market_cap_entries

    unique_market_cap_assets = sorted(
        {str(asset_identifier) for asset_identifier in market_cap_asset_identifiers}
    )
    supply_by_symbol = {
        entry.symbol.upper(): float(entry.circulating_supply)
        for entry in get_market_cap_entries(top_n=max(top_n, len(unique_market_cap_assets)))
        if entry.circulating_supply
    }
    supply_map: dict[str, float] = {}
    for asset_identifier in unique_market_cap_assets:
        supply = supply_by_symbol.get(_currency_symbol(asset_identifier))
        if supply:
            supply_map[asset_identifier] = supply
    return supply_map


def _resolve_portfolio_market_cap_bindings(
    asset_identifiers: Sequence[str],
) -> list[PortfolioMarketCapAssetBinding]:
    """Resolve source price assets to held portfolio assets and market-cap assets."""

    from ..assets.binance_asset_characteristics import (
        load_binance_asset_characteristics_lookup,
    )

    ordered_asset_identifiers = list(dict.fromkeys(str(asset) for asset in asset_identifiers))
    lookup = load_binance_asset_characteristics_lookup(
        asset_unique_identifiers=ordered_asset_identifiers
    )

    missing_rows: list[str] = []
    missing_properties: list[str] = []
    bindings: list[PortfolioMarketCapAssetBinding] = []
    for asset_identifier in ordered_asset_identifiers:
        row = lookup.by_asset_unique_identifier.get(asset_identifier)
        if row is None:
            missing_rows.append(asset_identifier)
            continue
        if not row.base_asset_unique_identifier or not row.quote_asset_unique_identifier:
            missing_properties.append(asset_identifier)
            continue

        portfolio_asset_unique_identifier = (
            asset_identifier
            if asset_identifier.endswith(BINANCE_FUTURES_UID_SUFFIX)
            else row.base_asset_unique_identifier
        )
        bindings.append(
            PortfolioMarketCapAssetBinding(
                asset_identifier=asset_identifier,
                unique_identifier=portfolio_asset_unique_identifier,
                base_asset_unique_identifier=row.base_asset_unique_identifier,
                quote_asset_unique_identifier=row.quote_asset_unique_identifier,
                spot_reference_asset_unique_identifier=row.base_asset_unique_identifier,
            )
        )

    if missing_rows:
        raise RuntimeError(
            "Missing BinanceAssetCharacteristics rows for portfolio tradable assets: "
            f"{missing_rows!r}. Register the Binance assets before building the portfolio."
        )
    if missing_properties:
        raise RuntimeError(
            "BinanceAssetCharacteristics rows are missing base/quote asset properties for "
            f"portfolio tradable assets: {missing_properties!r}."
        )

    return bindings


def _portfolio_quote_asset(bindings: Sequence[PortfolioMarketCapAssetBinding]) -> str:
    """The one Asset every held Asset is priced in: the portfolio's currency."""

    quotes = sorted({binding.quote_asset_unique_identifier for binding in bindings})
    if len(quotes) != 1:
        raise ValueError(f"A portfolio needs one quote Asset; its Assets are priced in {quotes!r}.")
    return quotes[0]


def _market_cap_signal_asset_scope(
    bindings: Sequence[PortfolioMarketCapAssetBinding],
) -> list[MarketCapSignalAsset]:
    return [
        MarketCapSignalAsset(
            asset_identifier=binding.unique_identifier,
            spot_reference_asset_unique_identifier=(binding.spot_reference_asset_unique_identifier),
        )
        for binding in bindings
    ]


def _emit(emit: EmitFn | None, line: str) -> None:
    if emit is not None:
        emit(line)


def _publication_summary(publication: Any) -> str:
    if publication is None:
        return "nothing new"
    return f"{publication.written:,} new rows, through {publication.last_time}"


def _signal_start(source_bars_node: Any, asset_identifiers: Sequence[str]) -> pd.Timestamp:
    """The latest first bar of ``asset_identifiers``; the signal starts after it.

    ``MarketCap`` weights an Asset over its whole window, also before its first market cap, and a
    rebalance cannot size an Asset that had no price yet.
    """

    first_bars = source_bars_node.output_metadata.get_data_updates().index_min or {}
    without_bars = sorted(set(asset_identifiers) - set(first_bars))
    if without_bars:
        raise ValueError("Source bars are missing for: " + ", ".join(without_bars))
    return max(pd.Timestamp(first_bars[identifier]) for identifier in asset_identifiers)


def _market_cap_time_series_identifier() -> str:
    """Return the registered market-cap MetaTable identifier consumed by ms-markets."""

    return BinanceMarketCapStorage.metatable_identifier()


def _attach_market_cap_source(signal: Any, market_cap_node: Any) -> Any:
    """Bind the project-owned market-cap DataNode as the signal's explicit dependency."""

    signal._historical_market_cap_ts = market_cap_node
    return signal


def _build_source_bars_node(
    *,
    asset_identifiers: Sequence[str],
    frequency_id: str,
    namespace: str | None,
    emit: EmitFn | None,
) -> Any:
    """Build the shared Binance bar dependency used by both portfolio graph branches."""

    from ..assets.msm_runtime import attach_bars_runtime
    from ..data_nodes.binance_bars_storage import trade_time_bars_storage

    include_futures_scope = any(
        str(asset_identifier).endswith(BINANCE_FUTURES_UID_SUFFIX)
        for asset_identifier in asset_identifiers
    )
    attach_bars_runtime(
        [trade_time_bars_storage(frequency_id)],
        include_futures_scope=include_futures_scope,
    )

    config = BinanceTradeTimeBarsConfig(
        frequency_id=frequency_id,
        asset_list=list(asset_identifiers),
    )
    kwargs: dict[str, Any] = {}
    if namespace:
        kwargs["hash_namespace"] = namespace
    node = BinanceTradeTimeBarsNode(config=config, **kwargs)
    assets = node.get_asset_list()
    _emit(
        emit,
        f"source bars scope resolved: {len(assets):,} assets for {frequency_id} trade-time bars",
    )
    return node


def build_market_cap_portfolio(
    asset_category_unique_identifier: str,
    *,
    frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    num_top_assets: int = DEFAULT_NUM_TOP_ASSETS,
    quote_asset: str = "USDT",
    commission_fee: float = DEFAULT_COMMISSION_FEE,
    namespace: str | None = None,
    asset_identifiers: Sequence[str] | None = None,
    emit: EmitFn | None = None,
) -> PortfolioBuildResult:
    """Build + run + persist a market-cap portfolio for one Binance market-cap category.

    ``asset_identifiers`` may be supplied by the caller (e.g. the ``portfolio mkcap`` flow, which
    resolves the universe class-agnostically for spot or USD-M futures). When omitted, the spot category
    resolver is used.
    """

    frequency_id = normalize_market_cap_portfolio_frequency(frequency_id)

    from msm.api.indices import Index, IndexType
    from msm_portfolios.accounting import (
        MarketPriceValuationModel,
        PortfolioAccountingConfiguration,
    )
    from msm_portfolios.configuration import (
        BacktestingWeightsConfig,
        MarketsTimeSeries,
        PortfolioBuildConfiguration,
        PortfolioConfiguration,
        PortfolioMarketsConfig,
    )
    from msm_portfolios.contrib.signals.market_cap import MarketCap, MarketCapConfig
    from msm_portfolios.rebalance_strategy import (
        ImmediateSignal,
        ProportionalExecutionCostModel,
    )
    from msm_portfolios.recipes import run_portfolio

    from ..assets.binance_spot_scope import (
        resolve_spot_assets_from_category_unique_identifier,
    )
    from .series_instances import (
        BinancePortfolioEventLedgerStorage,
        BinancePortfolioRebalanceStateStorage,
        BinanceSignalWeightsStorage,
    )

    # 1. Universe + supply anchor -----------------------------------------------------------------
    if asset_identifiers is None:
        assets = resolve_spot_assets_from_category_unique_identifier(
            asset_category_unique_identifier
        )
        asset_identifiers = [str(a.unique_identifier) for a in assets]
    asset_identifiers = list(dict.fromkeys(str(a) for a in asset_identifiers))
    if not asset_identifiers:
        raise ValueError(
            f"AssetCategory {asset_category_unique_identifier!r} resolved to no assets."
        )
    _emit(emit, f"portfolio universe resolved: {len(asset_identifiers):,} assets")
    source_price_asset_identifiers = _source_price_asset_identifiers_for_market_cap_assets(
        asset_identifiers,
        quote_asset=quote_asset,
    )
    portfolio_market_cap_bindings = _resolve_portfolio_market_cap_bindings(
        source_price_asset_identifiers
    )
    market_cap_asset_identifiers = sorted(
        {
            binding.spot_reference_asset_unique_identifier
            for binding in portfolio_market_cap_bindings
        }
    )
    supply_map: Mapping[str, float] = _build_supply_map(
        market_cap_asset_identifiers,
        num_top_assets,
    )
    missing_supply = sorted(set(market_cap_asset_identifiers) - set(supply_map))
    _emit(
        emit,
        "circulating supply anchors resolved: "
        f"{len(supply_map):,}/{len(market_cap_asset_identifiers):,}",
    )
    if missing_supply:
        _emit(
            emit,
            f"missing supply anchors for {len(missing_supply):,} market-cap assets; "
            "matching portfolio assets will be skipped",
        )

    # 2. Price source (our bars) + return-anchored market-cap series ------------------------------
    source_bars_node = _build_source_bars_node(
        asset_identifiers=source_price_asset_identifiers,
        frequency_id=frequency_id,
        namespace=namespace,
        emit=emit,
    )
    _emit(emit, "updating source bars ...")
    source_bars_node.run(update_tree=False)
    signal_start = _signal_start(
        source_bars_node,
        [
            binding.asset_identifier
            for binding in portfolio_market_cap_bindings
            if binding.spot_reference_asset_unique_identifier in supply_map
        ],
    )
    _emit(emit, f"every asset has a price from {signal_start}; the signal starts after it")

    market_cap_node = BinanceMarketCap(
        source_price_instance=source_bars_node,
        asset_identifiers=portfolio_market_cap_bindings,
        supply_map=supply_map,
        namespace=namespace,
    )

    # 3. ms-markets config: assets + prices + market-cap signal + rebalance -----------------------
    _emit(emit, "configuring MarketCap signal and immediate rebalance strategy ...")
    quote_asset_identifier = _portfolio_quote_asset(portfolio_market_cap_bindings)
    signal_asset_scope = _market_cap_signal_asset_scope(portfolio_market_cap_bindings)
    valuation_resolver = PortfolioValuationResolver.from_bindings(portfolio_market_cap_bindings)
    _emit(
        emit,
        "portfolio scopes resolved: "
        f"{len(signal_asset_scope):,} held assets, "
        f"{len(source_price_asset_identifiers):,} source price assets, "
        f"{len(market_cap_asset_identifiers):,} market-cap assets",
    )
    signal = MarketCap.from_signal_configuration(
        MarketCapConfig(
            asset_list=signal_asset_scope,
            market_cap_time_series=MarketsTimeSeries(
                unique_identifier=_market_cap_time_series_identifier()
            ),
            volatility_control_configuration=None,
            source_frequency=frequency_id,
            num_top_assets=num_top_assets,
        ),
        namespace=namespace,
        output_table=BinanceSignalWeightsStorage,
    )
    _attach_market_cap_source(signal, market_cap_node)
    signal.OFFSET_START = signal_start.to_pydatetime()

    portfolio_configuration = PortfolioConfiguration(
        portfolio_build_configuration=PortfolioBuildConfiguration(
            valuation_source_instance=build_held_asset_prices(
                source=source_bars_node,
                price_asset_by_held_asset=valuation_resolver.price_asset_by_held_asset,
                quote_asset_identifier=quote_asset_identifier,
                hash_namespace=namespace,
            ),
            valuation_column="close",
            valuation_asset_identifier=quote_asset_identifier,
            backtesting_weights_configuration=BacktestingWeightsConfig(
                signal_weights_instance=signal,
                rebalance_strategy_instance=ImmediateSignal(
                    calendar_events_instance=portfolio_calendar_events(
                        calendar_identifier=PORTFOLIO_CALENDAR_IDENTIFIER
                    ),
                    calendar_identifier=PORTFOLIO_CALENDAR_IDENTIFIER,
                    execution_cost_model_instances=(
                        ProportionalExecutionCostModel(rate=commission_fee),
                    ),
                ),
            ),
            # The signal is computed in the run, so the ledger opens before any signal can start.
            accounting_configuration=PortfolioAccountingConfiguration(
                initial_nav=DEFAULT_INITIAL_NAV,
                initial_state_time_index=PORTFOLIO_HISTORY_START,
                position_valuation_model_instance=MarketPriceValuationModel(
                    fail_on_missing_values=True
                ),
            ),
        ),
        portfolio_markets_configuration=PortfolioMarketsConfig(
            portfolio_name=f"Market-cap weighted — {asset_category_unique_identifier}",
        ),
    )

    # 4. Identity (calendar + index + portfolio), then run the graph and publish -----------------
    _emit(emit, "ensuring crypto 24/7 calendar and portfolio identity ...")
    calendar = ensure_crypto_24_7_calendar()
    link_assets_to_crypto_24_7_calendar(source_price_asset_identifiers)
    IndexType.upsert(
        index_type=PORTFOLIO_INDEX_TYPE,
        display_name="Portfolio",
        description="Portfolio index.",
    )
    published_index = Index.upsert(
        unique_identifier=build_published_index_unique_identifier(asset_category_unique_identifier),
        index_type=PORTFOLIO_INDEX_TYPE,
        display_name=f"Market-cap index — {asset_category_unique_identifier}",
        calculation_method="custom",
        value_format="decimal",
    )
    _emit(emit, "running the portfolio graph ...")
    run = run_portfolio(
        portfolio_configuration,
        rebalance_output_table=BinancePortfolioRebalanceStateStorage,
        event_ledger_output_table=BinancePortfolioEventLedgerStorage,
        namespace=namespace,
        portfolio_resolver=ConfigurationPortfolio(
            build_portfolio_unique_identifier(asset_category_unique_identifier),
            calendar.uid,
            published_index_uid=published_index.uid,
        ),
        portfolio_description=(
            f"Return-anchored market-cap portfolio for {asset_category_unique_identifier}."
        ),
    )
    _emit(emit, f"published portfolio weights: {_publication_summary(run.weights)}")
    _emit(emit, f"published portfolio values: {_publication_summary(run.values)}")

    return PortfolioBuildResult(
        asset_category_unique_identifier=asset_category_unique_identifier,
        portfolio_unique_identifier=str(run.portfolio.unique_identifier),
        portfolio_uid=str(run.portfolio.uid),
        asset_count=len(signal_asset_scope),
        frequency_id=frequency_id,
    )


__all__ = [
    "PortfolioBuildResult",
    "build_market_cap_portfolio",
    "normalize_market_cap_portfolio_frequency",
]
