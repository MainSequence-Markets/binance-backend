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
from typing import Any, Callable

import pandas as pd
from pydantic import BaseModel, ConfigDict
from msm.settings import ASSET_IDENTIFIER_DIMENSION

from ..data_nodes import BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode
from ..settings import BINANCE_FUTURES_UID_SUFFIX
from .config import (
    DEFAULT_COMMISSION_FEE,
    DEFAULT_NUM_TOP_ASSETS,
    DEFAULT_PORTFOLIO_FREQUENCY_ID,
    PORTFOLIO_CALENDAR_IDENTIFIER,
    PORTFOLIO_INDEX_TYPE,
    build_portfolio_index_unique_identifier,
    build_portfolio_unique_identifier,
)
from .calendar import ensure_crypto_24_7_calendar
from .market_cap_series import (
    BinanceMarketCap,
    BinanceMarketCapStorage,
)
from .market_cap_signal import BinanceMarketCapSignal
from .prices import resolve_bars_table_uid

EmitFn = Callable[[str], None]
_PORTFOLIO_DATA_START = dt.datetime(2017, 1, 1, tzinfo=dt.timezone.utc)
_PORTFOLIO_CALENDAR_START = dt.date(2018, 1, 1)
_PORTFOLIO_CALENDAR_END = dt.date(2028, 1, 1)


@dataclass(frozen=True)
class PortfolioBuildResult:
    asset_category_unique_identifier: str
    portfolio_unique_identifier: str
    portfolio_uid: str
    asset_count: int
    frequency_id: str


class PortfolioMarketCapAssetBinding(BaseModel):
    """Portfolio tradable asset plus its market-cap base-currency reference."""

    model_config = ConfigDict(frozen=True)

    asset_identifier: str
    unique_identifier: str
    base_asset_unique_identifier: str
    quote_asset_unique_identifier: str
    spot_reference_asset_unique_identifier: str


def _currency_symbol(asset_unique_identifier: str) -> str:
    symbol = str(asset_unique_identifier).split("__", 1)[0].strip().upper()
    if not symbol:
        raise ValueError(f"Cannot resolve currency symbol from {asset_unique_identifier!r}.")
    return symbol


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
    """Resolve tradable assets to their base-currency market-cap assets from sidecar properties."""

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

        bindings.append(
            PortfolioMarketCapAssetBinding(
                asset_identifier=asset_identifier,
                unique_identifier=asset_identifier,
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


def _interpolated_price_asset_scope(asset_identifiers: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(str(asset_identifier) for asset_identifier in asset_identifiers))


def _market_cap_signal_asset_scope(
    bindings: Sequence[PortfolioMarketCapAssetBinding],
) -> list[PortfolioMarketCapAssetBinding]:
    return list(bindings)


def _emit(emit: EmitFn | None, line: str) -> None:
    if emit is not None:
        emit(line)


def _run_result_failed(result: Any) -> bool:
    if isinstance(result, tuple) and result:
        return bool(result[0])
    if isinstance(result, dict):
        return any(_run_result_failed(value) for value in result.values())
    return False


def _run_result_frame(result: Any) -> pd.DataFrame | None:
    if isinstance(result, pd.DataFrame):
        return result
    if isinstance(result, tuple):
        for item in result:
            frame = _run_result_frame(item)
            if frame is not None:
                return frame
    if isinstance(result, dict):
        for item in result.values():
            frame = _run_result_frame(item)
            if frame is not None:
                return frame
    return None


def _raise_if_run_failed(result: Any, label: str) -> None:
    if _run_result_failed(result):
        raise RuntimeError(
            f"{label} DataNode update failed. See SDK logs above for details."
        )


def _frame_summary(frame: pd.DataFrame | None) -> str:
    if frame is None:
        return "result frame unavailable"
    if frame.empty:
        return "0 rows"

    parts = [f"{len(frame):,} rows"]
    if ASSET_IDENTIFIER_DIMENSION in frame.index.names:
        assets = frame.index.get_level_values(ASSET_IDENTIFIER_DIMENSION).unique()
        parts.append(f"{len(assets):,} assets")
    if "time_index" in frame.index.names:
        time_index = frame.index.get_level_values("time_index")
        parts.append(f"{time_index.min()} -> {time_index.max()}")
    return ", ".join(parts)


def _read_available_frame(node: Any, asset_identifiers: Sequence[str]) -> pd.DataFrame:
    frame = node.get_df_between_dates(
        start_date=_PORTFOLIO_DATA_START,
        great_or_equal=True,
        dimension_filters={ASSET_IDENTIFIER_DIMENSION: list(asset_identifiers)},
    )
    if frame is None:
        return pd.DataFrame()
    return frame


def _read_source_bars_frame(
    bars_table_uid: str,
    asset_identifiers: Sequence[str],
) -> pd.DataFrame:
    from mainsequence.meta_tables import APIDataNode

    return _read_available_frame(
        APIDataNode.build_from_table_uid(bars_table_uid),
        asset_identifiers,
    )


def _ensure_portfolio_calendar() -> Any:
    return ensure_crypto_24_7_calendar(
        valid_from=_PORTFOLIO_CALENDAR_START,
        valid_to=_PORTFOLIO_CALENDAR_END,
    )


def _market_cap_time_series_identifier() -> str:
    """Return the registered market-cap MetaTable identifier consumed by ms-markets."""

    return BinanceMarketCapStorage.metatable_identifier()


def _attach_market_cap_source(signal: Any, market_cap_node: Any) -> Any:
    """Bind the project-owned market-cap DataNode as the signal's explicit dependency."""

    signal._historical_market_cap_ts = market_cap_node
    return signal


def _run_source_bars_update(
    *,
    asset_category_unique_identifier: str,
    asset_identifiers: Sequence[str],
    frequency_id: str,
    namespace: str | None,
    emit: EmitFn | None,
) -> Any:
    """Run the real Binance trade-time bar producer before consumers read its table by UID."""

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
        asset_category_unique_identifier=asset_category_unique_identifier,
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
    _emit(emit, "running source bars update ...")
    result = node.run(debug_mode=True, force_update=True)
    _raise_if_run_failed(result, f"Binance {frequency_id} trade bars")
    _emit(
        emit,
        f"source bars update completed: {_frame_summary(_run_result_frame(result))}",
    )
    return result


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
    emit: EmitFn | None = None,
) -> PortfolioBuildResult:
    """Build + run + persist a market-cap portfolio for one Binance market-cap category.

    ``asset_identifiers`` may be supplied by the caller (e.g. the ``portfolio mkcap`` flow, which
    resolves the universe class-agnostically for spot or USD-M futures). When omitted, the spot category
    resolver is used.
    """

    from msm.api.indices import Index, IndexType
    from msm.api.portfolios import Portfolio
    from msm_portfolios.configuration import (
        BacktestingWeightsConfig,
        MarketsTimeSeries,
        PortfolioBuildConfiguration,
        PortfolioConfiguration,
        PortfolioExecutionConfiguration,
        PortfolioMarketsConfig,
    )
    from msm_portfolios.contrib.prices.data_nodes import (
        InterpolatedPrices,
        InterpolatedPricesConfig,
    )
    from msm_portfolios.contrib.signals.market_cap import MarketCapConfig
    from msm_portfolios.data_nodes import PortfoliosDataNode
    from msm_portfolios.enums import PriceTypeNames
    from msm_portfolios.rebalance_strategy import ImmediateSignal

    from ..assets.binance_spot_scope import (
        resolve_spot_assets_from_category_unique_identifier,
    )
    from .interpolated_prices_schema import (
        assert_interpolated_prices_storage_registered,
        source_cadence_from_meta_table,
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
    portfolio_market_cap_bindings = _resolve_portfolio_market_cap_bindings(
        asset_identifiers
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
    _run_source_bars_update(
        asset_category_unique_identifier=asset_category_unique_identifier,
        asset_identifiers=asset_identifiers,
        frequency_id=frequency_id,
        namespace=namespace,
        emit=emit,
    )
    bars_table_uid = resolve_bars_table_uid(frequency_id)
    _emit(emit, f"source bars table uid: {bars_table_uid}")
    available_source_bars = _read_source_bars_frame(bars_table_uid, asset_identifiers)
    if available_source_bars.empty:
        raise RuntimeError(
            f"Source {frequency_id!r} Binance trade bars are empty after the explicit "
            f"price update for {asset_category_unique_identifier!r}. The portfolio workflow "
            "is stopped before publishing market cap."
        )
    _emit(emit, f"source bars available: {_frame_summary(available_source_bars)}")

    market_cap_node = BinanceMarketCap(
        bars_table_uid=bars_table_uid,
        asset_identifiers=portfolio_market_cap_bindings,
        supply_map=supply_map,
        namespace=namespace,
    )
    _emit(emit, "publishing return-anchored market-cap series ...")
    market_cap_result = market_cap_node.run(
        debug_mode=True, update_tree=False, force_update=True
    )
    _raise_if_run_failed(market_cap_result, "Binance market-cap")
    market_cap_run_frame = _run_result_frame(market_cap_result)
    _emit(emit, f"market-cap run produced: {_frame_summary(market_cap_run_frame)}")
    if market_cap_run_frame is not None and market_cap_run_frame.empty:
        raise RuntimeError(
            "BinanceMarketCap.run(...) returned an empty frame after the source bars "
            "were explicitly updated. The portfolio workflow is stopped before entering "
            "the ms-markets signal/NAV graph."
        )
    available_market_cap = _read_available_frame(
        market_cap_node,
        market_cap_asset_identifiers,
    )
    if available_market_cap.empty:
        raise RuntimeError(
            "Market-cap series is empty after explicitly updating the source bars. "
            f"Check that {frequency_id!r} Binance trade bars exist for "
            f"{asset_category_unique_identifier!r}; the portfolio workflow is stopped before "
            "entering the ms-markets signal/NAV graph."
        )
    _emit(emit, f"market-cap series available: {_frame_summary(available_market_cap)}")

    # 3. ms-markets config: assets + prices + market-cap signal + rebalance -----------------------
    _emit(emit, "configuring MarketCap signal and immediate rebalance strategy ...")
    price_asset_scope = _interpolated_price_asset_scope(asset_identifiers)
    signal_asset_scope = _market_cap_signal_asset_scope(portfolio_market_cap_bindings)
    from mainsequence.client.metatables import TimeIndexMetaTable

    source_meta_table = TimeIndexMetaTable.get(uid=bars_table_uid)
    source_cadence = source_cadence_from_meta_table(source_meta_table)
    interpolated_storage, interpolated_meta_table = (
        assert_interpolated_prices_storage_registered(
            source_time_index_meta_table_uid=bars_table_uid,
            source_cadence=source_cadence,
            upsample_frequency_id=frequency_id,
        )
    )
    _emit(
        emit,
        "interpolated prices storage ready: "
        f"{interpolated_storage.__table__.name} "
        f"(uid={getattr(interpolated_meta_table, 'uid', None)})",
    )
    interpolated_prices_node = InterpolatedPrices(
        interpolation_config=InterpolatedPricesConfig(
            asset_list=price_asset_scope,
            upsample_frequency_id=frequency_id,
            intraday_bar_interpolation_rule="ffill",
            source_time_index_meta_table_uid=bars_table_uid,
        ),
        hash_namespace=namespace,
    )
    signal = BinanceMarketCapSignal.from_signal_configuration(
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
    )
    _attach_market_cap_source(signal, market_cap_node)
    rebalancer = ImmediateSignal(calendar_key=PORTFOLIO_CALENDAR_IDENTIFIER)

    portfolio_configuration = PortfolioConfiguration(
        portfolio_build_configuration=PortfolioBuildConfiguration(
            price_source_instance=interpolated_prices_node,
            price_column=PriceTypeNames.CLOSE,
            portfolio_prices_frequency=frequency_id,
            execution_configuration=PortfolioExecutionConfiguration(
                commission_fee=commission_fee
            ),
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
    _emit(emit, "ensuring crypto 24/7 calendar and portfolio identity ...")
    calendar = _ensure_portfolio_calendar()
    IndexType.upsert(
        index_type=PORTFOLIO_INDEX_TYPE,
        display_name="Portfolio",
        description="Portfolio index.",
    )
    portfolio_index = Index.upsert(
        unique_identifier=build_portfolio_index_unique_identifier(
            asset_category_unique_identifier
        ),
        index_type=PORTFOLIO_INDEX_TYPE,
        display_name=f"Market-cap index — {asset_category_unique_identifier}",
    )
    portfolio_unique_identifier = build_portfolio_unique_identifier(
        asset_category_unique_identifier
    )
    portfolio = Portfolio.upsert(
        unique_identifier=portfolio_unique_identifier,
        calendar_uid=calendar.uid,
        calendar_name=calendar.unique_identifier,
        portfolio_index_uid=portfolio_index.uid,
    )

    portfolio_values_node = PortfoliosDataNode(
        namespace=namespace
    ).set_portfolio_configuration(
        portfolio_configuration,
        portfolio_resolver=_ProjectPortfolioResolver(
            portfolio=portfolio, portfolio_index=portfolio_index
        ),
        portfolio_description=f"Return-anchored market-cap portfolio for {asset_category_unique_identifier}.",
    )
    _emit(emit, "running ms-markets portfolio values DataNode graph ...")
    portfolio_result = portfolio_values_node.run(
        debug_mode=True, update_tree=True, force_update=True
    )
    _raise_if_run_failed(portfolio_result, "Portfolio values")
    _emit(
        emit,
        f"portfolio DataNode graph completed: {_frame_summary(_run_result_frame(portfolio_result))}",
    )

    # Link the produced data nodes back onto the portfolio identity (phase 2 upsert).
    _emit(emit, "linking signal, weights, and portfolio DataNode uids ...")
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
