"""Resolve, preflight, and execute durable Binance market-cap portfolios."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

import pandas as pd

from src.portfolios.configurations import (
    BinanceMarketCapPortfolioConfiguration,
    PortfolioRebalanceConfiguration,
    get_portfolio_configuration,
    update_portfolio_configuration,
    validate_portfolio_references,
)
from src.portfolios.signal_history import (
    read_signal_observation_bounds,
    read_signal_observation_matrix,
)
from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal
from src.portfolios.valuation import (
    PortfolioValuationResolver,
    ValuationMappedPortfoliosDataNode,
)


@dataclass(frozen=True, slots=True)
class PortfolioPreflight:
    configuration_uid: str
    signal_configuration_uid: str
    signal_uid: str
    universe_uid: str
    valuation_quote_asset_identifier: str
    bars_configuration_uid: str
    bars_dataset_identifier: str
    held_asset_identifiers: tuple[str, ...]
    source_price_asset_identifiers: tuple[str, ...]
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]

    @property
    def allowed(self) -> bool:
        return not self.blockers

    def summary(self) -> dict[str, Any]:
        return {
            "configuration_uid": self.configuration_uid,
            "signal_configuration_uid": self.signal_configuration_uid,
            "signal_uid": self.signal_uid,
            "universe_uid": self.universe_uid,
            "valuation_quote_asset_identifier": self.valuation_quote_asset_identifier,
            "bars_configuration_uid": self.bars_configuration_uid,
            "bars_dataset_identifier": self.bars_dataset_identifier,
            "held_asset_identifiers": list(self.held_asset_identifiers),
            "source_price_asset_identifiers": list(self.source_price_asset_identifiers),
            "allowed": self.allowed,
            "blockers": list(self.blockers),
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True, slots=True)
class ResolvedPortfolioConfiguration:
    configuration: BinanceMarketCapPortfolioConfiguration
    signal_configuration: Any
    rebalance_configuration: PortfolioRebalanceConfiguration
    signal_uid: str
    signal_start_time: dt.datetime
    held_asset_identifiers: tuple[str, ...]
    source_price_asset_identifiers: tuple[str, ...]
    quote_asset_identifier: str
    bars_time_index_meta_table_uid: str
    valuation_resolver: PortfolioValuationResolver


@dataclass(frozen=True, slots=True)
class PortfolioExecutionGraph:
    valuation_source: Any
    calendar_events: Any
    portfolio_rebalance: Any
    portfolio_weights: Any
    portfolio_node: Any
    portfolio_row: Any


@dataclass(frozen=True, slots=True)
class PortfolioExecutionResult:
    configuration_uid: str
    signal_uid: str
    portfolio_uid: str
    portfolio_unique_identifier: str
    interpolation_result: Any
    calendar_events_result: Any
    rebalance_result: Any
    portfolio_weights_result: Any
    portfolio_result: Any

    def summary(self) -> dict[str, Any]:
        return {
            "configuration_uid": self.configuration_uid,
            "signal_uid": self.signal_uid,
            "portfolio_uid": self.portfolio_uid,
            "portfolio_unique_identifier": self.portfolio_unique_identifier,
            "interpolation": _summarize_run_result(self.interpolation_result),
            "calendar_events": _summarize_run_result(self.calendar_events_result),
            "rebalance": _summarize_run_result(self.rebalance_result),
            "portfolio_weights": _summarize_run_result(self.portfolio_weights_result),
            "portfolio": _summarize_run_result(self.portfolio_result),
        }


def portfolio_unique_identifier(configuration_uid: Any) -> str:
    return f"BINANCE_MCAP_PORTFOLIO__{str(configuration_uid).replace('-', '').upper()}"


def _latest_positive_assets(matrix: Any) -> tuple[str, ...]:
    if not matrix.time_indexes:
        return ()
    return tuple(
        sorted(
            asset.asset_identifier
            for asset in matrix.assets
            if asset.weights and float(asset.weights[-1]) > 0.0
        )
    )


def preflight_portfolio_configuration(configuration_uid: Any) -> PortfolioPreflight:
    """Resolve all portfolio dependencies without mutating provider or platform state."""
    from msm.api.calendars import Calendar

    configuration = get_portfolio_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Portfolio configuration {configuration_uid!s} does not exist.")
    signal_configuration, bars, rebalance, quote_asset = validate_portfolio_references(
        signal_configuration_uid=configuration.signal_configuration_uid,
        bars_configuration_uid=configuration.bars_configuration_uid,
        rebalance_configuration_uid=configuration.rebalance_configuration_uid,
        valuation_quote_asset_uid=configuration.valuation_quote_asset_uid,
    )
    bars_meta_table = bars.time_index_meta_table
    signal = build_universe_market_cap_signal(signal_configuration)
    matrix = read_signal_observation_matrix(signal_uid=signal.signal_uid, observation_limit=1)
    held_assets = _latest_positive_assets(matrix)
    blockers: list[str] = []
    warnings: list[str] = []
    if not held_assets:
        blockers.append(f"Signal {signal.signal_uid} has no published positive-weight observation.")
    quote_identifier = str(quote_asset.unique_identifier)
    source_assets: tuple[str, ...] = ()
    if held_assets:
        try:
            resolver = PortfolioValuationResolver.from_base_currency_assets(
                held_assets,
                quote_asset_identifier=quote_identifier,
            )
            source_assets = tuple(resolver.required_source_asset_identifiers(held_assets))
        except (RuntimeError, ValueError) as exc:
            blockers.append(str(exc))
    if Calendar.get_by_unique_identifier(rebalance.calendar_identifier) is None:
        blockers.append(f"Persisted Calendar {rebalance.calendar_identifier!r} is not registered.")
    cadence = None
    try:
        from src.portfolios.interpolated_prices_schema import (
            find_interpolated_prices_storage_for_source,
            source_cadence_from_meta_table,
        )

        cadence = source_cadence_from_meta_table(bars_meta_table)
        _storage, registered = find_interpolated_prices_storage_for_source(
            source_time_index_meta_table_uid=str(bars_meta_table.uid),
            source_cadence=cadence,
            upsample_frequency_id=configuration.upsample_frequency_id,
        )
        if registered is None:
            blockers.append(
                "Persistent InterpolatedPrices storage is not migrated for the selected bars table."
            )
    except (RuntimeError, ValueError) as exc:
        blockers.append(str(exc))
    if source_assets:
        from mainsequence.meta_tables import TimeIndexTableRef

        bars_ref = TimeIndexTableRef.from_uid(str(bars_meta_table.uid))
        latest_prices = bars_ref.get_last_observation(
            dimension_range_map=[
                {"coordinate": {"asset_identifier": identifier}} for identifier in source_assets
            ]
        )
        observed = (
            set()
            if latest_prices is None or latest_prices.empty
            else set(latest_prices.index.get_level_values("asset_identifier").astype(str))
        )
        missing_prices = sorted(set(source_assets) - observed)
        if missing_prices:
            blockers.append(
                "Selected bars table has no observations for: " + ", ".join(missing_prices)
            )
    if cadence is not None and cadence != configuration.upsample_frequency_id:
        warnings.append(
            f"Bars cadence {cadence!r} will be interpolated to "
            f"{configuration.upsample_frequency_id!r}."
        )
    return PortfolioPreflight(
        configuration_uid=str(configuration.uid),
        signal_configuration_uid=str(signal_configuration.uid),
        signal_uid=signal.signal_uid,
        universe_uid=str(signal_configuration.universe_uid),
        valuation_quote_asset_identifier=quote_identifier,
        bars_configuration_uid=str(configuration.bars_configuration_uid),
        bars_dataset_identifier=str(bars_meta_table.identifier),
        held_asset_identifiers=held_assets,
        source_price_asset_identifiers=source_assets,
        blockers=tuple(blockers),
        warnings=tuple(warnings),
    )


def resolve_portfolio_configuration(configuration_uid: Any) -> ResolvedPortfolioConfiguration:
    configuration = get_portfolio_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Portfolio configuration {configuration_uid!s} does not exist.")
    preflight = preflight_portfolio_configuration(configuration.uid)
    if not preflight.allowed:
        raise ValueError("Portfolio preflight is blocked: " + "; ".join(preflight.blockers))
    signal_configuration, bars, rebalance, _quote_asset = validate_portfolio_references(
        signal_configuration_uid=configuration.signal_configuration_uid,
        bars_configuration_uid=configuration.bars_configuration_uid,
        rebalance_configuration_uid=configuration.rebalance_configuration_uid,
        valuation_quote_asset_uid=configuration.valuation_quote_asset_uid,
    )
    bounds = read_signal_observation_bounds(signal_uid=preflight.signal_uid)
    if bounds.first_observation_at is None:
        raise ValueError("The configured signal has no observation history.")
    resolver = PortfolioValuationResolver.from_base_currency_assets(
        preflight.held_asset_identifiers,
        quote_asset_identifier=preflight.valuation_quote_asset_identifier,
    )
    return ResolvedPortfolioConfiguration(
        configuration=configuration,
        signal_configuration=signal_configuration,
        rebalance_configuration=rebalance,
        signal_uid=preflight.signal_uid,
        signal_start_time=bounds.first_observation_at,
        held_asset_identifiers=preflight.held_asset_identifiers,
        source_price_asset_identifiers=preflight.source_price_asset_identifiers,
        quote_asset_identifier=preflight.valuation_quote_asset_identifier,
        bars_time_index_meta_table_uid=str(bars.time_index_meta_table.uid),
        valuation_resolver=resolver,
    )


class QuoteMappedPortfoliosDataNode(ValuationMappedPortfoliosDataNode):
    """Value base-currency holdings from pair prices without republishing those prices."""

    def _calculate_portfolio_workflow_values(self) -> pd.DataFrame:
        from msm_portfolios.data_nodes import ASSET_IDENTIFIER
        from msm_portfolios.data_nodes.portfolios.temporal import (
            align_asset_observations,
            fetch_asset_observations,
            utc_index,
        )

        resolver = self._valuation_resolver_or_none()
        if resolver is None:
            return super()._calculate_portfolio_workflow_values()
        latest_value = self._latest_portfolio_time_index_value()
        start, end = self._valuation_window(latest_value)
        weights = self._executed_weights_between(start=start, end=end)
        if weights.empty:
            return pd.DataFrame()
        held_assets = list(
            dict.fromkeys(weights.index.get_level_values(ASSET_IDENTIFIER).astype(str).tolist())
        )
        source_assets = resolver.required_source_asset_identifiers(held_assets)
        valuation_window, valuation_seed = fetch_asset_observations(
            self.valuation_source,
            start=start,
            end=end,
            asset_identifiers=source_assets,
        )
        if valuation_window.empty:
            return pd.DataFrame()
        valuation_window = resolver.build_portfolio_valuation_frame(valuation_window)
        valuation_seed = resolver.build_portfolio_valuation_frame(valuation_seed)
        observation_index = utc_index(valuation_window.index.get_level_values("time_index"))
        if latest_value is not None:
            observation_index = observation_index[observation_index > pd.Timestamp(latest_value)]
        first_execution = weights.index.get_level_values("time_index").min()
        observation_index = observation_index[observation_index >= first_execution]
        if len(observation_index) == 0:
            return pd.DataFrame()
        calculation_index = observation_index
        if latest_value is not None:
            calculation_index = utc_index([latest_value, *observation_index])
        held_weights = self._weights_as_of(weights, calculation_index, held_assets)
        required = self._required_valuation_coordinates(
            held_weights=held_weights,
            valuation_assets=held_assets,
            override_asset=None,
        )
        aligned = align_asset_observations(
            pd.concat([valuation_seed, valuation_window]).sort_index(),
            target_index=calculation_index,
            asset_identifiers=held_assets,
            value_columns=[self.valuation_column],
            maximum_staleness=self.valuation_alignment_policy.maximum_staleness,
            fail_on_missing_values=self.valuation_alignment_policy.fail_on_missing_values,
            required_coordinates=required,
        )
        prices = (
            aligned[self.valuation_column]
            .unstack(ASSET_IDENTIFIER)
            .reindex(index=calculation_index, columns=held_assets)
        )
        eligible = (prices.notna() | ~required).all(axis=1)
        observation_index = observation_index.intersection(eligible[eligible].index)
        if len(observation_index) == 0:
            return pd.DataFrame()
        calculation_index = observation_index
        if latest_value is not None and bool(eligible.get(pd.Timestamp(latest_value), False)):
            calculation_index = utc_index([latest_value, *observation_index])
        prices = prices.reindex(calculation_index)
        held_weights = held_weights.reindex(calculation_index)
        returns = self._calculate_portfolio_returns(
            held_weights=held_weights,
            valuations=prices,
            executed_weights=weights,
            latest_value=latest_value,
        ).loc[observation_index]
        portfolio = self._apply_cumulative_portfolio_values(returns)
        portfolio["calculated_close"] = portfolio["close"]
        portfolio["close_time"] = portfolio.index
        return portfolio


def build_portfolio_graph(resolved: ResolvedPortfolioConfiguration) -> PortfolioExecutionGraph:
    from msm.api.portfolios import Portfolio
    from msm_portfolios.configuration import (
        BacktestingWeightsConfig,
        FrontEndDetails,
        PortfolioBuildConfiguration,
        PortfolioConfiguration,
        PortfolioExecutionConfiguration,
        PortfolioMarketsConfig,
        ValuationAlignmentPolicy,
    )
    from msm_portfolios.contrib.prices.data_nodes import (
        InterpolatedPrices,
        InterpolatedPricesConfig,
    )
    from msm_portfolios.data_nodes import (
        PortfolioCalendarEvents,
        PortfolioCalendarEventsConfiguration,
    )
    from msm_portfolios.rebalance_strategy import CalendarEventSignal

    from mainsequence.meta_tables import TimeIndexTableRef
    from src.portfolios.calendar import ensure_crypto_24_7_calendar

    configuration = resolved.configuration
    rebalance = resolved.rebalance_configuration
    signal = build_universe_market_cap_signal(resolved.signal_configuration)
    signal.set_runtime_asset_list(list(resolved.held_asset_identifiers))
    if signal.signal_uid != resolved.signal_uid:
        raise RuntimeError("Resolved signal identity changed while building the portfolio graph.")
    bars_ref = TimeIndexTableRef.from_uid(resolved.bars_time_index_meta_table_uid)
    valuation_source = InterpolatedPrices(
        interpolation_config=InterpolatedPricesConfig(
            asset_list=list(resolved.source_price_asset_identifiers),
            source_price_instance=bars_ref,
            upsample_frequency_id=configuration.upsample_frequency_id,
            intraday_bar_interpolation_rule=configuration.intraday_bar_interpolation_rule,
        )
    )
    calendar = ensure_crypto_24_7_calendar(
        valid_from=resolved.signal_start_time.date(),
        valid_to=dt.date.today() + dt.timedelta(days=1),
    )
    if str(calendar.unique_identifier) != rebalance.calendar_identifier:
        raise ValueError("The configured rebalance Calendar does not match CRYPTO_24_7.")
    calendar_events = PortfolioCalendarEvents(
        config=PortfolioCalendarEventsConfiguration(
            offset_start=resolved.signal_start_time,
            calendar_identifier=rebalance.calendar_identifier,
            session_label=rebalance.session_label,
            event_types=(rebalance.rebalance_event,),
        )
    )
    description = configuration.description or (
        "Universe-backed Binance market-cap portfolio valued from direct quote pairs."
    )
    portfolio_configuration = PortfolioConfiguration(
        portfolio_build_configuration=PortfolioBuildConfiguration(
            valuation_source_instance=valuation_source,
            valuation_column=configuration.valuation_column,
            valuation_alignment_policy=ValuationAlignmentPolicy(
                maximum_staleness=dt.timedelta(
                    seconds=configuration.valuation_maximum_staleness_seconds
                ),
                fail_on_missing_values=configuration.fail_on_missing_prices,
            ),
            execution_configuration=PortfolioExecutionConfiguration(
                commission_fee=configuration.commission_fee
            ),
            backtesting_weights_configuration=BacktestingWeightsConfig(
                signal_weights_instance=signal,
                rebalance_strategy_instance=CalendarEventSignal(
                    calendar_events_instance=calendar_events,
                    calendar_identifier=rebalance.calendar_identifier,
                    session_label=rebalance.session_label,
                    rebalance_event=rebalance.rebalance_event,
                    event_offset=dt.timedelta(seconds=rebalance.event_offset_seconds),
                    rebalance_cadence=rebalance.rebalance_cadence,
                    rebalance_weekday=rebalance.rebalance_weekday,
                ),
            ),
        ),
        portfolio_markets_configuration=PortfolioMarketsConfig(
            portfolio_name=configuration.name,
            front_end_details=FrontEndDetails(
                description=description,
                signal_name=resolved.signal_configuration.name,
                signal_description=signal.get_explanation(),
                rebalance_strategy_name="CalendarEventSignal",
                rebalance_strategy_description=(
                    f"Latest valid signal at persisted {rebalance.calendar_identifier} "
                    f"{rebalance.rebalance_event} events."
                ),
            ),
        ),
    )
    unique_identifier = portfolio_unique_identifier(configuration.uid)
    portfolio_row = Portfolio.upsert(
        unique_identifier=unique_identifier,
        calendar_uid=calendar.uid,
    )
    portfolio_node = QuoteMappedPortfoliosDataNode(
        portfolio_configuration=portfolio_configuration,
        portfolio_description=description,
    ).set_valuation_resolver(resolved.valuation_resolver)
    portfolio_node.target_portfolio = portfolio_row
    portfolio_node._explicit_portfolio_identifier = unique_identifier
    portfolio_node.OFFSET_START = resolved.signal_start_time
    portfolio_weights = portfolio_node.dependencies()["portfolio_weights"]
    portfolio_rebalance = portfolio_weights.portfolio_rebalance
    if portfolio_rebalance is None:
        raise RuntimeError("ms-markets did not construct PortfolioRebalance.")
    portfolio_rebalance.OFFSET_START = resolved.signal_start_time
    portfolio_weights.OFFSET_START = resolved.signal_start_time
    return PortfolioExecutionGraph(
        valuation_source=valuation_source,
        calendar_events=calendar_events,
        portfolio_rebalance=portfolio_rebalance,
        portfolio_weights=portfolio_weights,
        portfolio_node=portfolio_node,
        portfolio_row=portfolio_row,
    )


def execute_portfolio_configuration(configuration_uid: Any) -> PortfolioExecutionResult:
    """Run interpolation, calendar, rebalance, weights and valuation explicitly."""
    from src.assets.msm_runtime import create_portfolio_markets_runtime

    create_portfolio_markets_runtime()
    resolved = resolve_portfolio_configuration(configuration_uid)
    graph = build_portfolio_graph(resolved)
    interpolation_result = graph.valuation_source.run(update_tree=False)
    calendar_events_result = graph.calendar_events.run(update_tree=False)
    signal_statistics = graph.portfolio_node.signal_weights.get_update_statistics()
    signal_statistics.filter_identity_level(level=1, filters=[resolved.signal_uid])
    graph.portfolio_node.signal_weights.update_statistics = signal_statistics
    rebalance_result = graph.portfolio_rebalance.run(update_tree=False)
    portfolio_weights_result = graph.portfolio_weights.run(update_tree=False)
    portfolio_result = graph.portfolio_node.run(update_tree=False, update_pointers=True)
    persisted = getattr(graph.portfolio_node, "target_portfolio", None) or graph.portfolio_row
    if resolved.configuration.portfolio_uid is None or str(
        resolved.configuration.portfolio_uid
    ) != str(persisted.uid):
        update_portfolio_configuration(
            resolved.configuration.uid,
            portfolio_uid=uuid.UUID(str(persisted.uid)),
        )
    return PortfolioExecutionResult(
        configuration_uid=str(resolved.configuration.uid),
        signal_uid=resolved.signal_uid,
        portfolio_uid=str(persisted.uid),
        portfolio_unique_identifier=str(persisted.unique_identifier),
        interpolation_result=interpolation_result,
        calendar_events_result=calendar_events_result,
        rebalance_result=rebalance_result,
        portfolio_weights_result=portfolio_weights_result,
        portfolio_result=portfolio_result,
    )


def _summarize_run_result(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, dict):
        return {key: _summarize_run_result(item) for key, item in value.items()}
    if isinstance(value, tuple) and len(value) == 2:
        error, frame = value
        if error:
            raise RuntimeError("Portfolio stage failed; inspect the JobRun logs.")
        return {"error": False, "rows": int(getattr(frame, "shape", (0,))[0])}
    uid = getattr(value, "uid", None)
    return {"uid": str(uid)} if uid is not None else str(value)


__all__ = [
    "PortfolioExecutionGraph",
    "PortfolioExecutionResult",
    "PortfolioPreflight",
    "QuoteMappedPortfoliosDataNode",
    "ResolvedPortfolioConfiguration",
    "build_portfolio_graph",
    "execute_portfolio_configuration",
    "portfolio_unique_identifier",
    "preflight_portfolio_configuration",
    "resolve_portfolio_configuration",
]
