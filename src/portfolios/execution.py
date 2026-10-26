"""Resolve, preflight, and execute durable Binance market-cap portfolios."""

from __future__ import annotations

import datetime as dt
import logging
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
from src.portfolios.exposure import (
    BinancePortfolioExposureMapping,
    resolve_usdm_perpetual_exposure_mappings,
)
from src.portfolios.exposure_signal import build_portfolio_exposure_signal
from src.portfolios.series_storage import (
    interpolated_prices_storage_arguments,
    portfolio_series_tables,
    signal_weights_table,
)
from src.portfolios.signal_history import (
    read_signal_observation_bounds,
    read_signal_observation_matrix,
)
from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal
from src.portfolios.valuation import (
    PortfolioValuationResolver,
    PortfolioValuationRoute,
    ValuationMappedPortfoliosDataNode,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FundingCoverage:
    asset_identifier: str
    first_event_at: dt.datetime | None
    last_event_at: dt.datetime | None
    event_count: int

    def summary(self) -> dict[str, Any]:
        def iso(value: dt.datetime | None) -> str | None:
            return None if value is None else value.isoformat().replace("+00:00", "Z")

        return {
            "asset_identifier": self.asset_identifier,
            "first_event_at": iso(self.first_event_at),
            "last_event_at": iso(self.last_event_at),
            "event_count": self.event_count,
        }


@dataclass(frozen=True, slots=True)
class PortfolioPreflight:
    configuration_uid: str
    signal_configuration_uid: str
    source_signal_uid: str
    portfolio_signal_uid: str
    universe_uid: str
    derived_universe_uid: str | None
    exposure_type: str
    initial_nav: float | None
    valuation_quote_asset_identifier: str
    bars_configuration_uid: str
    bars_dataset_identifier: str
    held_asset_identifiers: tuple[str, ...]
    source_price_asset_identifiers: tuple[str, ...]
    exposure_mappings: tuple[BinancePortfolioExposureMapping, ...]
    funding_dataset_identifier: str | None
    funding_coverage: tuple[FundingCoverage, ...]
    execution_fact_simulation_available: bool
    portfolio_engine_composition_available: bool
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]

    @property
    def allowed(self) -> bool:
        return not self.blockers

    def summary(self) -> dict[str, Any]:
        return {
            "configuration_uid": self.configuration_uid,
            "signal_configuration_uid": self.signal_configuration_uid,
            "source_signal_uid": self.source_signal_uid,
            "portfolio_signal_uid": self.portfolio_signal_uid,
            "universe_uid": self.universe_uid,
            "derived_universe_uid": self.derived_universe_uid,
            "exposure_type": self.exposure_type,
            "initial_nav": self.initial_nav,
            "valuation_quote_asset_identifier": self.valuation_quote_asset_identifier,
            "bars_configuration_uid": self.bars_configuration_uid,
            "bars_dataset_identifier": self.bars_dataset_identifier,
            "held_asset_identifiers": list(self.held_asset_identifiers),
            "source_price_asset_identifiers": list(self.source_price_asset_identifiers),
            "exposure_mappings": [mapping.summary() for mapping in self.exposure_mappings],
            "funding_dataset_identifier": self.funding_dataset_identifier,
            "funding_coverage": [coverage.summary() for coverage in self.funding_coverage],
            "execution_fact_simulation_available": self.execution_fact_simulation_available,
            "portfolio_engine_composition_available": (self.portfolio_engine_composition_available),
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
    exposure_mappings: tuple[BinancePortfolioExposureMapping, ...] = ()
    # Whether interpolation writes this connector's InterpolatedPrices table (registered in the
    # Environment) rather than the Markets copy earlier revisions created (ADR 0047).
    interpolated_prices_in_provider_namespace: bool = True


@dataclass(frozen=True, slots=True)
class PortfolioExecutionGraph:
    valuation_source: Any
    calendar_events: Any
    portfolio_rebalance: Any
    portfolio_weights: Any
    portfolio_node: Any
    portfolio_row: Any


@dataclass(frozen=True, slots=True)
class PositionAwarePortfolioExecutionGraph:
    valuation_source: Any
    portfolio_marks: Any
    calendar_events: Any
    portfolio_signal: Any
    funding_source: Any
    portfolio_engine: Any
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
    exposure_type: str = "spot_currency"
    mark_result: Any = None
    portfolio_signal_result: Any = None
    funding_result: Any = None
    dataset_catalog: Any = None

    def summary(self) -> dict[str, Any]:
        return {
            "exposure_type": self.exposure_type,
            "configuration_uid": self.configuration_uid,
            "signal_uid": self.signal_uid,
            "portfolio_uid": self.portfolio_uid,
            "portfolio_unique_identifier": self.portfolio_unique_identifier,
            "interpolation": _summarize_run_result(self.interpolation_result),
            "calendar_events": _summarize_run_result(self.calendar_events_result),
            "rebalance": _summarize_run_result(self.rebalance_result),
            "portfolio_weights": _summarize_run_result(self.portfolio_weights_result),
            "portfolio": _summarize_run_result(self.portfolio_result),
            "marks": _summarize_run_result(self.mark_result),
            "portfolio_signal": _summarize_run_result(self.portfolio_signal_result),
            "funding": _summarize_run_result(self.funding_result),
            "dataset_catalog": _summarize_catalog_state(self.dataset_catalog),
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


def coordinated_execution_simulation_available() -> bool:
    """Return whether ms-markets exposes its coordinated accounting engine."""

    from msm_portfolios.data_nodes import PortfolioEngine
    from msm_portfolios.rebalance_strategy import (
        InstrumentExecutionSpec,
        TargetWeightExecutionModel,
    )

    return all(
        (
            callable(getattr(PortfolioEngine, "calculate_backtest", None)),
            bool(InstrumentExecutionSpec.model_fields),
            bool(TargetWeightExecutionModel.model_fields),
        )
    )


def binance_position_aware_portfolio_job_available() -> bool:
    """Return whether this connector composes the new engine in its durable Job."""

    return True


def _read_funding_coverage(
    asset_identifiers: tuple[str, ...],
    *,
    start: dt.datetime | None,
) -> tuple[tuple[FundingCoverage, ...], tuple[str, ...]]:
    from metatables import TimeIndexTableRef
    from src.funding.storage import BinancePerpetualFundingRateStorage

    if not asset_identifiers:
        return (), ()
    blockers: list[str] = []
    try:
        source = TimeIndexTableRef.from_uid(
            str(BinancePerpetualFundingRateStorage.get_time_index_meta_table().uid)
        )
        frame = source.get_df_between_dates(
            start_date=start,
            great_or_equal=True,
            dimension_filters={"asset_identifier": list(asset_identifiers)},
        )
    except (LookupError, RuntimeError, ValueError) as exc:
        return (), (f"Canonical Binance perpetual funding dataset is unavailable: {exc}",)

    flat = pd.DataFrame() if frame is None else frame.copy().reset_index()
    if not flat.empty:
        flat["time_index"] = pd.to_datetime(flat["time_index"], utc=True)
        duplicate_revisions = (
            flat.groupby(
                ["asset_identifier", "source_event_identifier"],
                dropna=False,
            )["source_revision"]
            .nunique()
            .loc[lambda values: values > 1]
        )
        if not duplicate_revisions.empty:
            affected = [f"{asset}:{event}" for asset, event in duplicate_revisions.index.tolist()]
            blockers.append(
                "Funding source corrections require unsupported tail replay: "
                + ", ".join(sorted(affected))
            )

    coverage: list[FundingCoverage] = []
    for identifier in asset_identifiers:
        selected = (
            pd.DataFrame()
            if flat.empty
            else flat[flat["asset_identifier"].astype(str) == identifier]
        )
        if selected.empty:
            coverage.append(FundingCoverage(identifier, None, None, 0))
            continue
        times = selected["time_index"].sort_values()
        coverage.append(
            FundingCoverage(
                asset_identifier=identifier,
                first_event_at=pd.Timestamp(times.iloc[0]).to_pydatetime(),
                last_event_at=pd.Timestamp(times.iloc[-1]).to_pydatetime(),
                event_count=len(selected),
            )
        )
    return tuple(coverage), tuple(blockers)


def _require_observed_funding_coverage(
    asset_identifiers: tuple[str, ...],
    *,
    start: dt.datetime,
) -> tuple[FundingCoverage, ...]:
    coverage, blockers = _read_funding_coverage(asset_identifiers, start=start)
    if blockers:
        raise ValueError("Funding coverage validation is blocked: " + "; ".join(blockers))
    missing = [item.asset_identifier for item in coverage if item.event_count == 0]
    if missing:
        raise ValueError(
            "Canonical funding backfill produced no settled events for: " + ", ".join(missing)
        )
    return coverage


def preflight_portfolio_configuration(configuration_uid: Any) -> PortfolioPreflight:
    """Resolve semantic dependencies without mutating provider or platform state."""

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
    source_signal = build_universe_market_cap_signal(signal_configuration)
    source_signal_table = signal_weights_table(signal_configuration)
    matrix = read_signal_observation_matrix(
        signal_uid=source_signal.signal_uid,
        observation_limit=1000,
        output_table=source_signal_table,
    )
    current_source_assets = _latest_positive_assets(matrix)
    all_source_assets = matrix.historical_asset_identifiers
    blockers: list[str] = []
    warnings: list[str] = []
    if not current_source_assets:
        blockers.append(
            f"Signal {source_signal.signal_uid} has no published positive-weight observation."
        )

    quote_identifier = str(quote_asset.unique_identifier)
    exposure_type = str(configuration.exposure_type)
    derived_universe_uid = getattr(signal_configuration, "derived_universe_uid", None)
    exposure_mappings: tuple[BinancePortfolioExposureMapping, ...] = ()
    held_assets = current_source_assets
    source_assets: tuple[str, ...] = ()
    portfolio_signal_uid = source_signal.signal_uid
    funding_dataset_identifier: str | None = None
    funding_coverage: tuple[FundingCoverage, ...] = ()
    execution_simulation_available = coordinated_execution_simulation_available()
    engine_composition_available = binance_position_aware_portfolio_job_available()

    if exposure_type == "spot_currency":
        if current_source_assets:
            try:
                resolver = PortfolioValuationResolver.from_base_currency_assets(
                    current_source_assets,
                    quote_asset_identifier=quote_identifier,
                )
                source_assets = tuple(
                    resolver.required_source_asset_identifiers(current_source_assets)
                )
            except (LookupError, RuntimeError, ValueError) as exc:
                blockers.append(str(exc))
    elif exposure_type == "usdm_perpetual":
        from src.funding.storage import BinancePerpetualFundingRateStorage

        funding_dataset_identifier = str(
            BinancePerpetualFundingRateStorage.__markets_base_identifier__
        )
        if all_source_assets and derived_universe_uid is not None:
            try:
                from src.universes.derived_registry import (
                    exposure_mapping_from_row,
                    get_derived_universe,
                    list_derived_universe_mappings,
                )

                derived = get_derived_universe(derived_universe_uid)
                if derived is None:
                    raise LookupError(
                        f"Derived Universe {derived_universe_uid!s} does not exist."
                    )
                if derived.target_type != "usdm_perpetual":
                    raise ValueError(
                        "Portfolio Futures exposure does not match its Derived Universe."
                    )
                if derived.valuation_quote_asset_uid != configuration.valuation_quote_asset_uid:
                    raise ValueError(
                        "Portfolio valuation quote does not match its Derived Universe."
                    )
                persisted = list_derived_universe_mappings(
                    derived_universe_uid,
                    active_only=False,
                )
                exposure_mappings = tuple(
                    exposure_mapping_from_row(row) for row in persisted
                )
                held_assets = tuple(
                    sorted(mapping.held_asset_identifier for mapping in exposure_mappings)
                )
                source_assets = held_assets
                if set(all_source_assets) - set(held_assets):
                    raise ValueError(
                        "Signal history contains target Assets not tracked by its "
                        "Derived Universe mappings."
                    )
                current_targets = {
                    row.target_asset_identifier for row in persisted if row.is_active
                }
                if set(current_source_assets) != current_targets:
                    raise ValueError(
                        "Latest signal membership does not match the active Derived Universe."
                    )
            except (LookupError, RuntimeError, ValueError) as exc:
                blockers.append(str(exc))
                held_assets = ()
                source_assets = ()
        elif all_source_assets:
            try:
                exposure_mappings = resolve_usdm_perpetual_exposure_mappings(
                    all_source_assets,
                    valuation_quote_asset=quote_asset,
                )
                held_assets = tuple(mapping.held_asset_identifier for mapping in exposure_mappings)
                source_assets = held_assets
                portfolio_signal_uid = build_portfolio_exposure_signal(
                    configuration,
                    source_signal_uid=source_signal.signal_uid,
                    mappings=exposure_mappings,
                    maximum_forward_fill_seconds=(
                        signal_configuration.maximum_forward_fill_seconds
                    ),
                ).signal_uid
            except (LookupError, RuntimeError, ValueError) as exc:
                blockers.append(str(exc))
                held_assets = ()
                source_assets = ()
        bounds = read_signal_observation_bounds(
            signal_uid=source_signal.signal_uid, output_table=source_signal_table
        )
        funding_coverage, funding_blockers = _read_funding_coverage(
            held_assets,
            start=bounds.first_observation_at,
        )
        blockers.extend(funding_blockers)
        if funding_coverage:
            missing_funding = [
                item.asset_identifier for item in funding_coverage if item.event_count == 0
            ]
            if missing_funding:
                warnings.append(
                    "The Portfolio Job will backfill canonical funding history for: "
                    + ", ".join(missing_funding)
                )
            warnings.append(
                "Funding preflight verifies stored observed-event coverage; due-event "
                "completeness is enforced again by position accounting."
            )
        if not execution_simulation_available:
            blockers.append(
                "The installed ms-markets release does not provide coordinated "
                "target-weight execution simulation with signed quantities. "
                "USD-M perpetual accounting cannot run without canonical execution facts."
            )
        elif not engine_composition_available:
            blockers.append(
                "ms-markets coordinated target-weight execution simulation is installed, "
                "but the Binance PortfolioEngine Job composition is not yet implemented."
            )
    else:
        blockers.append(f"Unsupported portfolio exposure_type {exposure_type!r}.")

    if Calendar.get_by_unique_identifier(rebalance.calendar_identifier) is None:
        blockers.append(f"Persisted Calendar {rebalance.calendar_identifier!r} is not registered.")
    cadence = None
    try:
        from src.portfolios.interpolated_prices_schema import (
            resolve_interpolated_prices_storage,
            source_cadence_from_meta_table,
        )

        cadence = source_cadence_from_meta_table(bars_meta_table)
        _storage, registered, _provider = resolve_interpolated_prices_storage(
            source_time_index_meta_table_uid=str(bars_meta_table.uid),
            source_cadence=cadence,
            upsample_frequency_id=configuration.upsample_frequency_id,
            intraday_bar_interpolation_rule=configuration.intraday_bar_interpolation_rule,
        )
        if registered is None:
            blockers.append(
                "Persistent InterpolatedPrices storage is not migrated for the selected bars table."
            )
    except (RuntimeError, ValueError) as exc:
        blockers.append(str(exc))
    if source_assets:
        from metatables import TimeIndexTableRef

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
        source_signal_uid=source_signal.signal_uid,
        portfolio_signal_uid=portfolio_signal_uid,
        universe_uid=str(signal_configuration.universe_uid),
        derived_universe_uid=(
            None if derived_universe_uid is None else str(derived_universe_uid)
        ),
        exposure_type=exposure_type,
        initial_nav=configuration.initial_nav,
        valuation_quote_asset_identifier=quote_identifier,
        bars_configuration_uid=str(configuration.bars_configuration_uid),
        bars_dataset_identifier=str(bars_meta_table.identifier),
        held_asset_identifiers=held_assets,
        source_price_asset_identifiers=source_assets,
        exposure_mappings=exposure_mappings,
        funding_dataset_identifier=funding_dataset_identifier,
        funding_coverage=funding_coverage,
        execution_fact_simulation_available=execution_simulation_available,
        portfolio_engine_composition_available=engine_composition_available,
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
    bounds = read_signal_observation_bounds(
        signal_uid=preflight.source_signal_uid,
        output_table=signal_weights_table(signal_configuration),
    )
    if bounds.first_observation_at is None:
        raise ValueError("The configured signal has no observation history.")
    from src.portfolios.interpolated_prices_schema import (
        resolve_interpolated_prices_storage,
        source_cadence_from_meta_table,
    )

    _storage, _registered, interpolation_in_provider = resolve_interpolated_prices_storage(
        source_time_index_meta_table_uid=str(bars.time_index_meta_table.uid),
        source_cadence=source_cadence_from_meta_table(bars.time_index_meta_table),
        upsample_frequency_id=configuration.upsample_frequency_id,
        intraday_bar_interpolation_rule=configuration.intraday_bar_interpolation_rule,
    )
    if configuration.exposure_type == "spot_currency":
        resolver = PortfolioValuationResolver.from_base_currency_assets(
            preflight.held_asset_identifiers,
            quote_asset_identifier=preflight.valuation_quote_asset_identifier,
        )
    else:
        resolver = PortfolioValuationResolver(
            [
                PortfolioValuationRoute(identifier, identifier)
                for identifier in preflight.held_asset_identifiers
            ]
        )
    return ResolvedPortfolioConfiguration(
        configuration=configuration,
        signal_configuration=signal_configuration,
        rebalance_configuration=rebalance,
        signal_uid=preflight.portfolio_signal_uid,
        signal_start_time=bounds.first_observation_at,
        held_asset_identifiers=preflight.held_asset_identifiers,
        source_price_asset_identifiers=preflight.source_price_asset_identifiers,
        quote_asset_identifier=preflight.valuation_quote_asset_identifier,
        bars_time_index_meta_table_uid=str(bars.time_index_meta_table.uid),
        valuation_resolver=resolver,
        exposure_mappings=preflight.exposure_mappings,
        interpolated_prices_in_provider_namespace=interpolation_in_provider,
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


def build_position_aware_portfolio_graph(
    resolved: ResolvedPortfolioConfiguration,
) -> PositionAwarePortfolioExecutionGraph:
    """Compose the released PortfolioEngine for linear Binance USD-M perpetuals."""

    from msm.api.portfolios import Portfolio
    from msm_portfolios.accounting import PortfolioAccountingConfiguration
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
        PortfolioEngine,
    )
    from msm_portfolios.rebalance_strategy import (
        CalendarEventSignal,
        ProportionalExecutionCostModel,
        TargetWeightExecutionModel,
    )

    from metatables import TimeIndexTableRef
    from src.funding.accounting import (
        build_binance_usdm_funding_cash_flow_model,
        resolve_usdm_perpetual_funding_terms,
    )
    from src.funding.data_node import (
        BinancePerpetualFundingRateConfig,
        BinancePerpetualFundingRateDataNode,
    )
    from src.portfolios.accounting import (
        BinanceUsdmVariationMarginCashFlowModel,
        BinanceUsdmVariationMarginValuationModel,
        build_usdm_instrument_execution_specs,
    )
    from src.portfolios.calendar import ensure_crypto_24_7_calendar
    from src.portfolios.marks import (
        BinancePortfolioMarkConfig,
        BinancePortfolioMarks,
    )

    configuration = resolved.configuration
    rebalance = resolved.rebalance_configuration
    if configuration.exposure_type != "usdm_perpetual":
        raise ValueError("Position-aware graph requires usdm_perpetual exposure.")
    if configuration.initial_nav is None:
        raise ValueError("USD-M perpetual accounting requires initial_nav.")

    source_signal = build_universe_market_cap_signal(resolved.signal_configuration)
    if resolved.signal_configuration.derived_universe_uid is not None:
        portfolio_signal = source_signal
    else:
        source_signal.set_runtime_asset_list(
            [mapping.source_currency_identifier for mapping in resolved.exposure_mappings]
        )
        portfolio_signal = build_portfolio_exposure_signal(
            configuration,
            source_signal_uid=source_signal.signal_uid,
            source_signal=source_signal,
            mappings=resolved.exposure_mappings,
            maximum_forward_fill_seconds=(
                resolved.signal_configuration.maximum_forward_fill_seconds
            ),
        )
    if portfolio_signal.signal_uid != resolved.signal_uid:
        raise RuntimeError("Resolved signal identity changed while building the accounting graph.")

    tables = portfolio_series_tables(configuration)
    bars_ref = TimeIndexTableRef.from_uid(resolved.bars_time_index_meta_table_uid)
    valuation_source = InterpolatedPrices(
        interpolation_config=InterpolatedPricesConfig(
            asset_list=list(resolved.source_price_asset_identifiers),
            source_price_instance=bars_ref,
            upsample_frequency_id=configuration.upsample_frequency_id,
            intraday_bar_interpolation_rule=(configuration.intraday_bar_interpolation_rule),
        ),
        **interpolated_prices_storage_arguments(
            provider_registered=resolved.interpolated_prices_in_provider_namespace
        ),
    )
    portfolio_marks = BinancePortfolioMarks(
        config=BinancePortfolioMarkConfig(
            offset_start=resolved.signal_start_time,
            asset_list=list(resolved.held_asset_identifiers),
            source_price_instance=valuation_source,
            price_asset_identifier=resolved.quote_asset_identifier,
            price_column=configuration.valuation_column,
        )
    )
    funding_source = BinancePerpetualFundingRateDataNode(
        config=BinancePerpetualFundingRateConfig(
            asset_list=list(resolved.held_asset_identifiers),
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
        ),
        **_output_table(tables, "calendar_events"),
    )

    terms_by_asset = resolve_usdm_perpetual_funding_terms(
        resolved.held_asset_identifiers,
        valuation_asset_identifier=resolved.quote_asset_identifier,
    )
    maximum_staleness = dt.timedelta(seconds=configuration.valuation_maximum_staleness_seconds)
    variation_margin_model = BinanceUsdmVariationMarginCashFlowModel(
        mark_source=portfolio_marks,
        terms_by_asset_identifier=terms_by_asset,
        valuation_asset_identifier=resolved.quote_asset_identifier,
    )
    funding_model = build_binance_usdm_funding_cash_flow_model(
        resolved.held_asset_identifiers,
        valuation_asset_identifier=resolved.quote_asset_identifier,
        funding_source=funding_source,
    )
    strategy = CalendarEventSignal(
        calendar_events_instance=calendar_events,
        calendar_identifier=rebalance.calendar_identifier,
        session_label=rebalance.session_label,
        rebalance_event=rebalance.rebalance_event,
        event_offset=dt.timedelta(seconds=rebalance.event_offset_seconds),
        rebalance_cadence=rebalance.rebalance_cadence,
        rebalance_weekday=rebalance.rebalance_weekday,
        execution_model_instance=TargetWeightExecutionModel(
            instrument_specs=build_usdm_instrument_execution_specs(resolved.exposure_mappings),
            price_column="price",
            maximum_staleness=maximum_staleness,
        ),
        execution_cost_model_instances=(
            ProportionalExecutionCostModel(rate=configuration.commission_fee),
        ),
    )
    accounting_configuration = PortfolioAccountingConfiguration(
        valuation_asset_identifier=resolved.quote_asset_identifier,
        initial_nav=float(configuration.initial_nav),
        initial_state_time_index=(resolved.signal_start_time - dt.timedelta(microseconds=1)),
        position_valuation_model_instance=(
            BinanceUsdmVariationMarginValuationModel(
                valuation_source=portfolio_marks,
                maximum_staleness=maximum_staleness,
            )
        ),
        lifecycle_event_model_instances=(
            variation_margin_model,
            funding_model,
        ),
    )
    description = configuration.description or (
        "Universe-backed Binance market-cap portfolio expressed with linear "
        "USD-M perpetual Futures and ledger-based funding accounting."
    )
    portfolio_configuration = PortfolioConfiguration(
        portfolio_build_configuration=PortfolioBuildConfiguration(
            valuation_source_instance=portfolio_marks,
            valuation_column="price",
            valuation_alignment_policy=ValuationAlignmentPolicy(
                maximum_staleness=maximum_staleness,
                fail_on_missing_values=configuration.fail_on_missing_prices,
            ),
            execution_configuration=PortfolioExecutionConfiguration(
                commission_fee=configuration.commission_fee
            ),
            backtesting_weights_configuration=BacktestingWeightsConfig(
                signal_weights_instance=portfolio_signal,
                rebalance_strategy_instance=strategy,
            ),
            accounting_configuration=accounting_configuration,
        ),
        portfolio_markets_configuration=PortfolioMarketsConfig(
            portfolio_name=configuration.name,
            front_end_details=FrontEndDetails(
                description=description,
                signal_name=resolved.signal_configuration.name,
                signal_description=portfolio_signal.get_explanation(),
                rebalance_strategy_name="CalendarEventSignal",
                rebalance_strategy_description=(
                    "TargetWeightExecutionModel with explicit USD-M contract "
                    "terms, variation margin, funding, and costs."
                ),
            ),
        ),
    )
    unique_identifier = portfolio_unique_identifier(configuration.uid)
    portfolio_row = Portfolio.upsert(
        unique_identifier=unique_identifier,
        calendar_uid=calendar.uid,
    )
    portfolio_engine = PortfolioEngine.from_portfolio_configuration(
        portfolio_configuration,
        portfolio_identifier=unique_identifier,
        **_output_table(tables, "event_ledger"),
    )
    portfolio_engine.OFFSET_START = accounting_configuration.initial_state_time_index
    return PositionAwarePortfolioExecutionGraph(
        valuation_source=valuation_source,
        portfolio_marks=portfolio_marks,
        calendar_events=calendar_events,
        portfolio_signal=portfolio_signal,
        funding_source=funding_source,
        portfolio_engine=portfolio_engine,
        portfolio_row=portfolio_row,
    )


def build_portfolio_graph(
    resolved: ResolvedPortfolioConfiguration,
) -> PortfolioExecutionGraph | PositionAwarePortfolioExecutionGraph:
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

    from metatables import TimeIndexTableRef
    from src.portfolios.calendar import ensure_crypto_24_7_calendar

    configuration = resolved.configuration
    rebalance = resolved.rebalance_configuration
    if configuration.exposure_type == "usdm_perpetual":
        return build_position_aware_portfolio_graph(resolved)
    if configuration.exposure_type != "spot_currency":
        raise ValueError(f"Unsupported portfolio exposure_type {configuration.exposure_type!r}.")
    signal = build_universe_market_cap_signal(resolved.signal_configuration)
    signal.set_runtime_asset_list(list(resolved.held_asset_identifiers))
    if signal.signal_uid != resolved.signal_uid:
        raise RuntimeError("Resolved signal identity changed while building the portfolio graph.")
    tables = portfolio_series_tables(configuration)
    bars_ref = TimeIndexTableRef.from_uid(resolved.bars_time_index_meta_table_uid)
    valuation_source = InterpolatedPrices(
        interpolation_config=InterpolatedPricesConfig(
            asset_list=list(resolved.source_price_asset_identifiers),
            source_price_instance=bars_ref,
            upsample_frequency_id=configuration.upsample_frequency_id,
            intraday_bar_interpolation_rule=configuration.intraday_bar_interpolation_rule,
        ),
        **interpolated_prices_storage_arguments(
            provider_registered=resolved.interpolated_prices_in_provider_namespace
        ),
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
        ),
        **_output_table(tables, "calendar_events"),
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
    instance_tables = (
        {}
        if tables is None
        else {
            "output_table": tables.values,
            "weights_output_table": tables.weights,
            "rebalance_output_table": tables.rebalance_state,
        }
    )
    portfolio_node = QuoteMappedPortfoliosDataNode(
        portfolio_configuration=portfolio_configuration,
        portfolio_description=description,
        **instance_tables,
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
    if isinstance(graph, PositionAwarePortfolioExecutionGraph):
        mark_result = graph.portfolio_marks.run(update_tree=False)
        portfolio_signal_result = graph.portfolio_signal.run(update_tree=False)
        funding_result = graph.funding_source.run(update_tree=False)
        _require_observed_funding_coverage(
            resolved.held_asset_identifiers,
            start=resolved.signal_start_time,
        )
        portfolio_result = graph.portfolio_engine.run(
            update_tree=False,
            update_pointers=True,
        )
        persisted = graph.portfolio_row
        if resolved.configuration.portfolio_uid is None or str(
            resolved.configuration.portfolio_uid
        ) != str(persisted.uid):
            update_portfolio_configuration(
                resolved.configuration.uid,
                portfolio_uid=uuid.UUID(str(persisted.uid)),
            )
        catalog = register_portfolio_series_catalog(resolved, portfolio_uid=persisted.uid)
        return PortfolioExecutionResult(
            configuration_uid=str(resolved.configuration.uid),
            signal_uid=resolved.signal_uid,
            portfolio_uid=str(persisted.uid),
            portfolio_unique_identifier=str(persisted.unique_identifier),
            interpolation_result=interpolation_result,
            calendar_events_result=calendar_events_result,
            rebalance_result=None,
            portfolio_weights_result=None,
            portfolio_result=portfolio_result,
            exposure_type="usdm_perpetual",
            mark_result=mark_result,
            portfolio_signal_result=portfolio_signal_result,
            funding_result=funding_result,
            dataset_catalog=catalog,
        )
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
    catalog = register_portfolio_series_catalog(resolved, portfolio_uid=persisted.uid)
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
        dataset_catalog=catalog,
    )


def _output_table(tables: Any, name: str) -> dict[str, Any]:
    """``output_table=`` for an updater of a provider portfolio; nothing on core tables."""

    return {} if tables is None else {"output_table": getattr(tables, name)}


def register_portfolio_series_catalog(
    resolved: ResolvedPortfolioConfiguration, *, portfolio_uid: Any
) -> Any | None:
    """Record a provider portfolio's instances in the Markets catalog after its run (ADR 0047).

    The run's rows are already written to this connector's instances, so a refused registration
    (for example while the Markets workload has no ``data_viewer`` on them yet) does not fail the
    run: it is logged and reported as ``dataset_catalog.error`` in the run summary, and the next
    run registers again. Until then Markets reads the portfolio from the core tables.
    """

    from msm.api.remote import MarketsApiError

    from src.portfolios.series_storage import register_portfolio_series

    try:
        return register_portfolio_series(
            resolved.configuration,
            resolved.signal_configuration,
            portfolio_uid=portfolio_uid,
            signal_uid=resolved.signal_uid,
        )
    except (LookupError, PermissionError, ValueError, MarketsApiError) as exc:
        logger.warning(
            "Portfolio %s was not registered in the Markets portfolio catalog: %s",
            portfolio_uid,
            exc,
        )
        return {"error": f"{type(exc).__name__}: {exc}"}


def _summarize_catalog_state(value: Any) -> Any:
    if value is None:
        return None
    dump = getattr(value, "model_dump", None)
    state = dump(mode="json") if callable(dump) else dict(value)
    return {
        key: state.get(key)
        for key in ("population_state", "row_count", "latest_time_index", "error")
        if key in state
    }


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
    "FundingCoverage",
    "PortfolioExecutionGraph",
    "PositionAwarePortfolioExecutionGraph",
    "PortfolioExecutionResult",
    "PortfolioPreflight",
    "QuoteMappedPortfoliosDataNode",
    "ResolvedPortfolioConfiguration",
    "build_portfolio_graph",
    "build_position_aware_portfolio_graph",
    "binance_position_aware_portfolio_job_available",
    "coordinated_execution_simulation_available",
    "execute_portfolio_configuration",
    "portfolio_unique_identifier",
    "preflight_portfolio_configuration",
    "register_portfolio_series_catalog",
    "resolve_portfolio_configuration",
]
