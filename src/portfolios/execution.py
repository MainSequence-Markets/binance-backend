"""Resolve, preflight, and execute durable Binance market-cap portfolios.

A run is ms-markets' ``run_portfolio``: it runs the ledger's graph (the prices, the calendar
events, the signal, the rebalance state and the ledger, all in this connector's own tables) and
publishes the portfolio's weights and values to Markets (docs/adr/0024).
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

import pandas as pd

from src.portfolios.config import DEFAULT_INITIAL_NAV, PORTFOLIO_HISTORY_START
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
from src.portfolios.series_instances import interpolated_prices_storage
from src.portfolios.signal_history import (
    read_signal_observation_bounds,
    read_signal_observation_matrix,
)
from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal
from src.portfolios.valuation import PortfolioValuationResolver, PortfolioValuationRoute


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
    current_asset_identifiers: tuple[str, ...]
    held_asset_identifiers: tuple[str, ...]
    source_price_asset_identifiers: tuple[str, ...]
    exposure_mappings: tuple[BinancePortfolioExposureMapping, ...]
    funding_dataset_identifier: str | None
    funding_coverage: tuple[FundingCoverage, ...]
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
            "current_asset_identifiers": list(self.current_asset_identifiers),
            "held_asset_identifiers": list(self.held_asset_identifiers),
            "source_price_asset_identifiers": list(self.source_price_asset_identifiers),
            "exposure_mappings": [mapping.summary() for mapping in self.exposure_mappings],
            "funding_dataset_identifier": self.funding_dataset_identifier,
            "funding_coverage": [coverage.summary() for coverage in self.funding_coverage],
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
    funding_coverage: tuple[FundingCoverage, ...] = ()


@dataclass(frozen=True, slots=True)
class PortfolioRunPlan:
    """What this connector gives ms-markets' ``run_portfolio``."""

    portfolio_configuration: Any
    portfolio_description: str
    unique_identifier: str
    calendar_uid: Any


@dataclass(frozen=True, slots=True)
class PortfolioExecutionResult:
    configuration_uid: str
    signal_uid: str
    portfolio_uid: str
    portfolio_unique_identifier: str
    exposure_type: str
    # What the run published to Markets (``SeriesPublication``); ``None`` when nothing was new.
    portfolio_weights: Any
    portfolio_values: Any
    first_rebalance: bool

    def summary(self) -> dict[str, Any]:
        return {
            "exposure_type": self.exposure_type,
            "configuration_uid": self.configuration_uid,
            "signal_uid": self.signal_uid,
            "portfolio_uid": self.portfolio_uid,
            "portfolio_unique_identifier": self.portfolio_unique_identifier,
            "portfolio_weights": _summarize_publication(self.portfolio_weights),
            "portfolio_values": _summarize_publication(self.portfolio_values),
            "first_rebalance": self.first_rebalance,
        }


def _summarize_publication(publication: Any) -> dict[str, Any]:
    if publication is None:
        return {"written": 0}
    last_time = publication.last_time
    return {
        "written": int(publication.written),
        "row_count": int(publication.row_count),
        "last_time": None if last_time is None else last_time.isoformat(),
    }


class ConfigurationPortfolio:
    """The ``portfolio_resolver`` of a run: the ``Portfolio`` row its configuration names."""

    def __init__(self, unique_identifier: str, calendar_uid: Any, **references: Any) -> None:
        self._values = {
            "unique_identifier": unique_identifier,
            "calendar_uid": calendar_uid,
            **references,
        }

    def get_or_create_from_configuration_hash(self, **_configuration: Any) -> Any:
        from msm.api.portfolios import Portfolio

        return Portfolio.upsert(**self._values)


def ledger_opening(signal_start_time: dt.datetime) -> dt.datetime:
    """When a portfolio's ledger opens, all in cash: the last UTC midnight before its signal.

    The first rebalance sizes its positions with the last price before it, which must be in the
    ledger's window, and a daily bar is stamped at midnight.
    """

    start = signal_start_time.astimezone(dt.timezone.utc)
    midnight = start.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight if midnight < start else midnight - dt.timedelta(days=1)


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
    matrix = read_signal_observation_matrix(
        signal_uid=source_signal.signal_uid,
        observation_limit=1000,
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
    held_assets: tuple[str, ...] = ()
    source_assets: tuple[str, ...] = ()
    portfolio_signal_uid = source_signal.signal_uid
    funding_dataset_identifier: str | None = None
    funding_coverage: tuple[FundingCoverage, ...] = ()

    if exposure_type == "spot_currency":
        # Every Asset the signal ever weighted, not only its current members: the ledger prices
        # what the portfolio held before the signal left it.
        held_assets = all_source_assets
        if current_source_assets:
            try:
                resolver = PortfolioValuationResolver.from_base_currency_assets(
                    held_assets,
                    quote_asset_identifier=quote_identifier,
                    current_asset_identifiers=current_source_assets,
                )
                source_assets = tuple(resolver.required_source_asset_identifiers(held_assets))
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
        bounds = read_signal_observation_bounds(signal_uid=source_signal.signal_uid)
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
    else:
        blockers.append(f"Unsupported portfolio exposure_type {exposure_type!r}.")

    if Calendar.get_by_unique_identifier(rebalance.calendar_identifier) is None:
        blockers.append(f"Persisted Calendar {rebalance.calendar_identifier!r} is not registered.")
    try:
        interpolated_prices_storage(bars_meta_table.physical_table_name)
    except ValueError as exc:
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
        current_asset_identifiers=current_source_assets,
        held_asset_identifiers=held_assets,
        source_price_asset_identifiers=source_assets,
        exposure_mappings=exposure_mappings,
        funding_dataset_identifier=funding_dataset_identifier,
        funding_coverage=funding_coverage,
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
    bounds = read_signal_observation_bounds(signal_uid=preflight.source_signal_uid)
    if bounds.first_observation_at is None:
        raise ValueError("The configured signal has no observation history.")
    if configuration.exposure_type == "spot_currency":
        resolver = PortfolioValuationResolver.from_base_currency_assets(
            preflight.held_asset_identifiers,
            quote_asset_identifier=preflight.valuation_quote_asset_identifier,
            current_asset_identifiers=preflight.current_asset_identifiers,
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
        funding_coverage=preflight.funding_coverage,
    )


def _signal(resolved: ResolvedPortfolioConfiguration) -> Any:
    """The signal the portfolio follows, which its run reads and never computes.

    A USD-M portfolio of a signal without a Derived Universe follows an exposure signal of its
    own, which its run does compute, from the currency signal's rows.
    """

    configuration = resolved.configuration
    signal_configuration = resolved.signal_configuration
    source_signal = build_universe_market_cap_signal(signal_configuration)
    if (
        configuration.exposure_type == "spot_currency"
        or signal_configuration.derived_universe_uid is not None
    ):
        signal = source_signal.read_in_portfolio(resolved.held_asset_identifiers)
    else:
        source_signal.read_in_portfolio(
            [mapping.source_currency_identifier for mapping in resolved.exposure_mappings]
        )
        signal = build_portfolio_exposure_signal(
            configuration,
            source_signal_uid=source_signal.signal_uid,
            source_signal=source_signal,
            mappings=resolved.exposure_mappings,
            maximum_forward_fill_seconds=signal_configuration.maximum_forward_fill_seconds,
        )
    if signal.signal_uid != resolved.signal_uid:
        raise RuntimeError("Resolved signal identity changed while building the portfolio run.")
    return signal


def _funding_node(resolved: ResolvedPortfolioConfiguration) -> Any:
    from src.funding.data_node import (
        BinancePerpetualFundingRateConfig,
        BinancePerpetualFundingRateDataNode,
    )

    return BinancePerpetualFundingRateDataNode(
        config=BinancePerpetualFundingRateConfig(asset_list=list(resolved.held_asset_identifiers))
    )


@dataclass(frozen=True, slots=True)
class _Accounting:
    """What differs between a spot and a USD-M portfolio."""

    valuation_source: Any
    valuation_column: str
    valuation_model: Any
    lifecycle_models: tuple[Any, ...]
    execution_model: Any | None
    explanation: str


def _spot_accounting(
    resolved: ResolvedPortfolioConfiguration, *, bars: Any, maximum_staleness: dt.timedelta
) -> _Accounting:
    """Hold currencies, each valued by the price of its direct pair with the quote Asset."""

    from msm_portfolios.accounting import MarketPriceValuationModel

    from src.portfolios.prices import build_held_asset_prices

    configuration = resolved.configuration
    return _Accounting(
        valuation_source=build_held_asset_prices(
            source=bars,
            price_asset_by_held_asset=resolved.valuation_resolver.price_asset_by_held_asset,
            quote_asset_identifier=resolved.quote_asset_identifier,
        ),
        valuation_column=configuration.valuation_column,
        valuation_model=MarketPriceValuationModel(
            maximum_staleness=maximum_staleness,
            fail_on_missing_values=configuration.fail_on_missing_prices,
        ),
        lifecycle_models=(),
        execution_model=None,
        explanation="each currency valued by its direct pair with the quote Asset",
    )


def _usdm_accounting(
    resolved: ResolvedPortfolioConfiguration, *, bars: Any, maximum_staleness: dt.timedelta
) -> _Accounting:
    """Hold USD-M perpetuals: marks, variation margin, funding and explicit contract terms."""

    from msm_portfolios.rebalance_strategy import TargetWeightExecutionModel

    from src.funding.accounting import (
        build_binance_usdm_funding_cash_flow_model,
        resolve_usdm_perpetual_funding_terms,
    )
    from src.portfolios.accounting import (
        BinanceUsdmVariationMarginCashFlowModel,
        BinanceUsdmVariationMarginValuationModel,
        build_usdm_instrument_execution_specs,
    )
    from src.portfolios.marks import BinancePortfolioMarkConfig, BinancePortfolioMarks
    from src.portfolios.prices import build_interpolated_prices

    held_assets = list(resolved.held_asset_identifiers)
    marks = BinancePortfolioMarks(
        config=BinancePortfolioMarkConfig(
            offset_start=PORTFOLIO_HISTORY_START,
            asset_list=held_assets,
            source_price_instance=build_interpolated_prices(
                source=bars, asset_identifiers=resolved.source_price_asset_identifiers
            ),
            price_asset_identifier=resolved.quote_asset_identifier,
            price_column=resolved.configuration.valuation_column,
        )
    )
    return _Accounting(
        valuation_source=marks,
        valuation_column="price",
        valuation_model=BinanceUsdmVariationMarginValuationModel(
            maximum_staleness=maximum_staleness
        ),
        lifecycle_models=(
            BinanceUsdmVariationMarginCashFlowModel(
                mark_source=marks,
                terms_by_asset_identifier=resolve_usdm_perpetual_funding_terms(
                    held_assets, valuation_asset_identifier=resolved.quote_asset_identifier
                ),
                valuation_asset_identifier=resolved.quote_asset_identifier,
            ),
            build_binance_usdm_funding_cash_flow_model(
                held_assets,
                valuation_asset_identifier=resolved.quote_asset_identifier,
                funding_source=_funding_node(resolved),
            ),
        ),
        execution_model=TargetWeightExecutionModel(
            instrument_specs=build_usdm_instrument_execution_specs(resolved.exposure_mappings)
        ),
        explanation="explicit USD-M contract terms, variation margin and funding",
    )


def build_portfolio_run(resolved: ResolvedPortfolioConfiguration) -> PortfolioRunPlan:
    """The ms-markets configuration of one durable portfolio, and its ``Portfolio`` identity.

    The ledger opens in cash with the configuration's initial NAV, in the quote Asset
    (``ledger_opening``); its published values are the NAV over it, so every portfolio starts
    at 1. The commission is a proportional cost of each fill's notional.
    """

    from msm_portfolios.accounting import PortfolioAccountingConfiguration
    from msm_portfolios.configuration import (
        BacktestingWeightsConfig,
        FrontEndDetails,
        PortfolioBuildConfiguration,
        PortfolioConfiguration,
        PortfolioMarketsConfig,
    )
    from msm_portfolios.rebalance_strategy import (
        CalendarEventSignal,
        ProportionalExecutionCostModel,
    )

    from metatables import TimeIndexTableRef
    from src.portfolios.calendar import (
        ensure_crypto_24_7_calendar,
        link_assets_to_crypto_24_7_calendar,
    )

    configuration = resolved.configuration
    rebalance = resolved.rebalance_configuration
    exposure_type = str(configuration.exposure_type)
    accounting_of = {"spot_currency": _spot_accounting, "usdm_perpetual": _usdm_accounting}
    if exposure_type not in accounting_of:
        raise ValueError(f"Unsupported portfolio exposure_type {exposure_type!r}.")
    if exposure_type == "usdm_perpetual" and configuration.initial_nav is None:
        raise ValueError("USD-M perpetual accounting requires initial_nav.")

    calendar = ensure_crypto_24_7_calendar()
    if str(calendar.unique_identifier) != rebalance.calendar_identifier:
        raise ValueError("The configured rebalance Calendar does not match CRYPTO_24_7.")
    link_assets_to_crypto_24_7_calendar(resolved.source_price_asset_identifiers)
    signal = _signal(resolved)
    accounting = accounting_of[exposure_type](
        resolved,
        bars=TimeIndexTableRef.from_uid(resolved.bars_time_index_meta_table_uid),
        maximum_staleness=dt.timedelta(seconds=configuration.valuation_maximum_staleness_seconds),
    )
    description = configuration.description or (
        f"Universe-backed Binance market-cap portfolio: {accounting.explanation}."
    )
    return PortfolioRunPlan(
        portfolio_configuration=PortfolioConfiguration(
            portfolio_build_configuration=PortfolioBuildConfiguration(
                valuation_source_instance=accounting.valuation_source,
                valuation_column=accounting.valuation_column,
                valuation_asset_identifier=resolved.quote_asset_identifier,
                backtesting_weights_configuration=BacktestingWeightsConfig(
                    signal_weights_instance=signal,
                    rebalance_strategy_instance=CalendarEventSignal(
                        calendar_events_instance=portfolio_calendar_events(
                            calendar_identifier=rebalance.calendar_identifier,
                            session_label=rebalance.session_label,
                        ),
                        calendar_identifier=rebalance.calendar_identifier,
                        session_label=rebalance.session_label,
                        rebalance_event=rebalance.rebalance_event,
                        event_offset=dt.timedelta(seconds=rebalance.event_offset_seconds),
                        rebalance_cadence=rebalance.rebalance_cadence,
                        rebalance_weekday=rebalance.rebalance_weekday,
                        execution_model_instance=accounting.execution_model,
                        execution_cost_model_instances=(
                            ProportionalExecutionCostModel(rate=configuration.commission_fee),
                        ),
                    ),
                ),
                accounting_configuration=PortfolioAccountingConfiguration(
                    initial_nav=float(configuration.initial_nav or DEFAULT_INITIAL_NAV),
                    initial_state_time_index=ledger_opening(resolved.signal_start_time),
                    position_valuation_model_instance=accounting.valuation_model,
                    lifecycle_event_model_instances=accounting.lifecycle_models,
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
                        f"Latest valid signal at each {rebalance.calendar_identifier} "
                        f"{rebalance.rebalance_event} event; each Asset trades at its next "
                        f"observed price, with {accounting.explanation}."
                    ),
                ),
            ),
        ),
        portfolio_description=description,
        unique_identifier=portfolio_unique_identifier(configuration.uid),
        calendar_uid=calendar.uid,
    )


def portfolio_calendar_events(*, calendar_identifier: str, session_label: str = "regular") -> Any:
    """The session opens and closes of a calendar, one update for all of its portfolios.

    A strategy needs both events: a trade waits for a session to be open.
    """

    from msm_portfolios.rebalance_strategy.immediate_signal import SESSION_EVENT_TYPES
    from msm_portfolios.time_index import (
        PortfolioCalendarEvents,
        PortfolioCalendarEventsConfiguration,
    )

    from src.portfolios.series_instances import BinancePortfolioCalendarEventsStorage

    return PortfolioCalendarEvents(
        config=PortfolioCalendarEventsConfiguration(
            offset_start=PORTFOLIO_HISTORY_START,
            calendar_identifier=calendar_identifier,
            session_label=session_label,
            event_types=SESSION_EVENT_TYPES,
        ),
        output_table=BinancePortfolioCalendarEventsStorage,
    )


def _backfill_missing_funding(resolved: ResolvedPortfolioConfiguration) -> None:
    """Fetch the funding of a held Future that has none, before the ledger books anything.

    The run fetches new funding events itself; it cannot tell a Future without funding history
    from one that owes none, and a booked ledger is not corrected afterwards.
    """

    if all(coverage.event_count > 0 for coverage in resolved.funding_coverage):
        return
    _funding_node(resolved).run(update_tree=False)
    _require_observed_funding_coverage(
        resolved.held_asset_identifiers, start=resolved.signal_start_time
    )


def execute_portfolio_configuration(configuration_uid: Any) -> PortfolioExecutionResult:
    """Run one portfolio configuration and publish its weights and values to Markets."""
    from msm_portfolios.recipes import run_portfolio

    from src.assets.msm_runtime import create_portfolio_markets_runtime
    from src.portfolios.series_instances import (
        BinancePortfolioEventLedgerStorage,
        BinancePortfolioRebalanceStateStorage,
    )

    create_portfolio_markets_runtime()
    resolved = resolve_portfolio_configuration(configuration_uid)
    plan = build_portfolio_run(resolved)
    _backfill_missing_funding(resolved)
    run = run_portfolio(
        plan.portfolio_configuration,
        rebalance_output_table=BinancePortfolioRebalanceStateStorage,
        event_ledger_output_table=BinancePortfolioEventLedgerStorage,
        portfolio_resolver=ConfigurationPortfolio(plan.unique_identifier, plan.calendar_uid),
        portfolio_description=plan.portfolio_description,
    )
    portfolio_uid = str(run.portfolio.uid)
    if str(resolved.configuration.portfolio_uid) != portfolio_uid:
        update_portfolio_configuration(
            resolved.configuration.uid, portfolio_uid=uuid.UUID(portfolio_uid)
        )
    return PortfolioExecutionResult(
        configuration_uid=str(resolved.configuration.uid),
        signal_uid=resolved.signal_uid,
        portfolio_uid=portfolio_uid,
        portfolio_unique_identifier=str(run.portfolio.unique_identifier),
        exposure_type=str(resolved.configuration.exposure_type),
        portfolio_weights=run.weights,
        portfolio_values=run.values,
        first_rebalance=bool(run.first_rebalance),
    )


__all__ = [
    "ConfigurationPortfolio",
    "FundingCoverage",
    "PortfolioExecutionResult",
    "PortfolioPreflight",
    "PortfolioRunPlan",
    "ResolvedPortfolioConfiguration",
    "build_portfolio_run",
    "execute_portfolio_configuration",
    "ledger_opening",
    "portfolio_calendar_events",
    "portfolio_unique_identifier",
    "preflight_portfolio_configuration",
    "resolve_portfolio_configuration",
]
