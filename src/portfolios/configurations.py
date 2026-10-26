"""Durable Universe-backed market-cap signal and portfolio configurations.

These connector-owned rows contain calculation intent plus one operational flag,
``scheduled``: whether the scheduled run of the kind's workflow-declared Job includes the
configuration. The Job's schedule, compute and image belong to its declaration in
``.mainsequence/workflows/binance-connectors-api.yaml``, and JobRuns own execution state
(ADR 0018). The ``job_uid`` column of the former one-Job-per-configuration design stays in
the schema but is no longer read or written.
"""

from __future__ import annotations

import datetime as dt
import math
import uuid
from collections.abc import Sequence
from typing import Any, ClassVar, Literal

from msm.api.base import MarketsMetaTableRow, operation_result_rows
from msm.base import MarketsBase, markets_table_args, new_markets_uid
from msm.models import AssetTable
from msm.models.portfolios import PortfolioTable
from pydantic import ConfigDict
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    or_,
    select,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from src.market_data.configurations import BinanceBarsConfigurationTable
from src.metatables import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin
from src.portfolios.series_storage import (
    SERIES_STORAGE_MARKETS,
    SERIES_STORAGE_PROVIDER,
    SeriesStorage,
    normalize_series_storage,
)
from src.universes.derived_registry import DerivedUniverseTable
from src.universes.registry import AssetUniverseTable

WeightingMethod = Literal["market_cap"]
RebalanceStrategy = Literal["calendar_event_signal"]
RebalanceEvent = Literal["market_open", "market_close"]
RebalanceCadence = Literal["every_session", "weekly"]
PortfolioExposureType = Literal["spot_currency", "usdm_perpetual"]

WEIGHTING_METHODS: tuple[WeightingMethod, ...] = ("market_cap",)
REBALANCE_STRATEGIES: tuple[RebalanceStrategy, ...] = ("calendar_event_signal",)
REBALANCE_EVENTS: tuple[RebalanceEvent, ...] = ("market_open", "market_close")
REBALANCE_CADENCES: tuple[RebalanceCadence, ...] = ("every_session", "weekly")
PORTFOLIO_EXPOSURE_TYPES: tuple[PortfolioExposureType, ...] = (
    "spot_currency",
    "usdm_perpetual",
)
DEFAULT_MAXIMUM_FORWARD_FILL_SECONDS = 172_800
DEFAULT_VALUATION_MAXIMUM_STALENESS_SECONDS = 86_400
DEFAULT_PORTFOLIO_CALENDAR_IDENTIFIER = "CRYPTO_24_7"
UTC = dt.timezone.utc
_UNSET = object()
_PORTFOLIO_SEMANTIC_FIELDS = frozenset(
    {
        "signal_configuration_uid",
        "bars_configuration_uid",
        "rebalance_configuration_uid",
        "valuation_quote_asset_uid",
        "exposure_type",
        "initial_nav",
        "upsample_frequency_id",
        "intraday_bar_interpolation_rule",
        "valuation_column",
        "valuation_maximum_staleness_seconds",
        "fail_on_missing_prices",
        "commission_fee",
    }
)


def utc_now() -> dt.datetime:
    return dt.datetime.now(UTC).replace(microsecond=0)


def _info(label: str, description: str) -> dict[str, str]:
    return {"label": label, "description": description}


class BinanceMarketCapSignalConfigurationTable(
    ProjectStorageNameMixin,
    BinanceMarketsMetaTableMixin,
    MarketsBase,
):
    """One durable definition of a Derived-Universe market-cap signal."""

    __project_storage_concept__ = "market_cap_signal_configuration"
    __markets_base_identifier__ = "BinanceMarketCapSignalConfiguration"
    __metatable_description__ = (
        "Durable Binance market-cap signal definitions linking one materialized Derived "
        "Universe to the project's canonical BinanceMarketCapTS dataset. The shared signal "
        "Job declared in the repository workflow runs them."
    )
    __table_args__ = markets_table_args(
        "BinanceMarketCapSignalConfiguration",
        CheckConstraint("weighting_method = 'market_cap'", name="market_cap_weighting_only"),
        CheckConstraint(
            "maximum_forward_fill_seconds > 0",
            name="positive_maximum_forward_fill",
        ),
        Index(None, "name"),
        Index(None, "universe_uid"),
        Index(None, "derived_universe_uid", unique=True),
        Index(None, "job_uid", unique=True),
    )

    uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_markets_uid,
        info=_info("Configuration UID", "Stable market-cap signal configuration identity."),
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info=_info("Name", "Human-readable name of the signal definition."),
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        info=_info("Description", "Optional operator-facing signal description."),
    )
    universe_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{AssetUniverseTable.__table__.fullname}.uid", ondelete="RESTRICT"),
        nullable=False,
        info=_info(
            "Source Universe UID",
            "Legacy-readable source AssetUniverse of the selected Derived Universe.",
        ),
    )
    derived_universe_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{DerivedUniverseTable.__table__.fullname}.uid", ondelete="RESTRICT"),
        nullable=True,
        info=_info(
            "Derived Universe UID",
            "Materialized target-instrument Universe signaled by this configuration.",
        ),
    )
    weighting_method: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="market_cap",
        info=_info("Weighting Method", "Pure proportional market-cap weighting method."),
    )
    maximum_forward_fill_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=DEFAULT_MAXIMUM_FORWARD_FILL_SECONDS,
        info=_info(
            "Maximum Forward Fill",
            "Maximum age in seconds of a signal observation used at a rebalance event.",
        ),
    )
    scheduled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        info=_info(
            "Scheduled",
            "Whether the scheduled run of the shared signal Job includes this configuration.",
        ),
    )
    series_storage: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="provider",
        server_default="markets",
        info=_info(
            "Series Storage",
            "Where this configuration's time series live: provider (this connector's "
            "binance-connectors instances) or markets (the ms-markets core tables, until "
            "`portfolio move-series` copies its history; ms-markets ADR 0047).",
        ),
    )
    job_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        info=_info(
            "Job UID",
            "Retired: the dedicated Job of the former one-Job-per-configuration design.",
        ),
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        info=_info("Created At", "UTC creation timestamp."),
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        info=_info("Updated At", "UTC timestamp of the latest configuration change."),
    )


class PortfolioRebalanceConfigurationTable(
    ProjectStorageNameMixin,
    BinanceMarketsMetaTableMixin,
    MarketsBase,
):
    """Reusable persisted-calendar rebalance configuration."""

    __project_storage_concept__ = "portfolio_rebalance_configuration"
    __markets_base_identifier__ = "PortfolioRebalanceConfiguration"
    __metatable_description__ = (
        "Reusable persisted-calendar rebalance definitions that select the latest valid "
        "signal at an actual crypto calendar session event."
    )
    __table_args__ = markets_table_args(
        "PortfolioRebalanceConfiguration",
        CheckConstraint("strategy = 'calendar_event_signal'", name="calendar_event_signal_only"),
        CheckConstraint("length(trim(calendar_identifier)) > 0", name="calendar_required"),
        CheckConstraint("length(trim(session_label)) > 0", name="session_required"),
        CheckConstraint(
            "rebalance_event IN ('market_open', 'market_close')",
            name="valid_rebalance_event",
        ),
        CheckConstraint(
            "rebalance_cadence IN ('every_session', 'weekly')",
            name="valid_rebalance_cadence",
        ),
        CheckConstraint(
            "rebalance_weekday BETWEEN 0 AND 6",
            name="valid_rebalance_weekday",
        ),
        Index(None, "name"),
        Index(None, "strategy"),
        Index(None, "calendar_identifier"),
    )

    uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_markets_uid,
        info=_info("Configuration UID", "Stable rebalance configuration identity."),
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info=_info("Name", "Human-readable rebalance configuration name."),
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        info=_info("Description", "Optional operator-facing rebalance description."),
    )
    strategy: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="calendar_event_signal",
        info=_info("Strategy", "Released CalendarEventSignal execution strategy."),
    )
    calendar_identifier: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default=DEFAULT_PORTFOLIO_CALENDAR_IDENTIFIER,
        info=_info("Calendar", "Canonical persisted Calendar unique_identifier."),
    )
    session_label: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="regular",
        info=_info("Session", "Persisted CalendarSession label used for rebalance events."),
    )
    rebalance_event: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="market_close",
        info=_info("Event", "Persisted market_open or market_close event used economically."),
    )
    event_offset_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info=_info("Event Offset", "Signed seconds added to the persisted calendar event."),
    )
    rebalance_cadence: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="every_session",
        info=_info("Cadence", "Every-session or weekly event-selection cadence."),
    )
    rebalance_weekday: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        info=_info("Weekday", "Weekday from 0 Monday through 6 Sunday for weekly cadence."),
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        info=_info("Created At", "UTC creation timestamp."),
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        info=_info("Updated At", "UTC timestamp of the latest configuration change."),
    )


class BinanceMarketCapPortfolioConfigurationTable(
    ProjectStorageNameMixin,
    BinanceMarketsMetaTableMixin,
    MarketsBase,
):
    """One durable analytical portfolio definition."""

    __project_storage_concept__ = "market_cap_portfolio_configuration"
    __markets_base_identifier__ = "BinanceMarketCapPortfolioConfiguration"
    __metatable_description__ = (
        "Durable Binance market-cap portfolio definitions composed from a canonical signal, "
        "one reusable Binance bars configuration, a persisted-calendar rebalance policy, and "
        "a currency valuation quote. Exposure is either direct currency holdings or mapped "
        "linear Binance USD-M perpetual Futures. The shared portfolio Job declared in the "
        "repository workflow runs them."
    )
    __table_args__ = markets_table_args(
        "BinanceMarketCapPortfolioConfiguration",
        CheckConstraint("upsample_frequency_id = '1d'", name="daily_upsample_only"),
        CheckConstraint("intraday_bar_interpolation_rule = 'ffill'", name="forward_fill_only"),
        CheckConstraint("length(trim(valuation_column)) > 0", name="valuation_column_required"),
        CheckConstraint(
            "valuation_maximum_staleness_seconds > 0", name="positive_valuation_staleness"
        ),
        CheckConstraint("commission_fee >= 0", name="nonnegative_commission_fee"),
        CheckConstraint(
            "exposure_type in ('spot_currency', 'usdm_perpetual')",
            name="supported_exposure_type",
        ),
        CheckConstraint(
            "initial_nav is null or initial_nav > 0",
            name="positive_initial_nav",
        ),
        CheckConstraint(
            "exposure_type != 'usdm_perpetual' or initial_nav is not null",
            name="futures_initial_nav_required",
        ),
        Index(None, "name"),
        Index(None, "signal_configuration_uid"),
        Index(None, "bars_configuration_uid"),
        Index(None, "rebalance_configuration_uid"),
        Index(None, "valuation_quote_asset_uid"),
        Index(None, "portfolio_uid", unique=True),
        Index(None, "job_uid", unique=True),
    )

    uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_markets_uid,
        info=_info("Configuration UID", "Stable analytical portfolio configuration identity."),
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info=_info("Name", "Human-readable portfolio name."),
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        info=_info("Description", "Optional analytical portfolio description."),
    )
    signal_configuration_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            f"{BinanceMarketCapSignalConfigurationTable.__table__.fullname}.uid",
            ondelete="RESTRICT",
        ),
        nullable=False,
        info=_info("Signal Configuration", "Universe-backed market-cap signal definition."),
    )
    bars_configuration_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            f"{BinanceBarsConfigurationTable.__table__.fullname}.uid",
            ondelete="RESTRICT",
        ),
        nullable=False,
        info=_info(
            "Bars Configuration UID",
            "Reusable Binance bars profile that internally resolves the valuation dataset.",
        ),
    )
    rebalance_configuration_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            f"{PortfolioRebalanceConfigurationTable.__table__.fullname}.uid",
            ondelete="RESTRICT",
        ),
        nullable=False,
        info=_info("Rebalance Configuration", "Persisted-calendar rebalance definition."),
    )
    valuation_quote_asset_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{AssetTable.__table__.fullname}.uid", ondelete="RESTRICT"),
        nullable=False,
        info=_info("Valuation Quote", "Currency Asset used to denominate portfolio valuation."),
    )
    exposure_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="spot_currency",
        info=_info(
            "Exposure Type",
            "Direct currency holdings or mapped linear Binance USD-M perpetual Futures.",
        ),
    )
    initial_nav: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        info=_info(
            "Initial NAV",
            "Strictly positive opening valuation-currency cash for position-aware portfolios.",
        ),
    )
    upsample_frequency_id: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="1d",
        info=_info(
            "Upsample Frequency", "Persistent interpolation target cadence; version one is 1d."
        ),
    )
    intraday_bar_interpolation_rule: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="ffill",
        info=_info(
            "Interpolation Rule", "Persistent price interpolation rule; version one is ffill."
        ),
    )
    valuation_column: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="close",
        info=_info("Valuation Column", "Source price column used to value base-currency holdings."),
    )
    valuation_maximum_staleness_seconds: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=DEFAULT_VALUATION_MAXIMUM_STALENESS_SECONDS,
        info=_info(
            "Valuation Staleness", "Maximum allowed age in seconds of an aligned source price."
        ),
    )
    fail_on_missing_prices: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        info=_info(
            "Fail on Missing Prices", "Whether any required missing valuation blocks calculation."
        ),
    )
    commission_fee: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.00018,
        info=_info("Commission Fee", "Non-negative proportional turnover fee."),
    )
    portfolio_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(f"{PortfolioTable.__table__.fullname}.uid", ondelete="SET NULL"),
        nullable=True,
        info=_info("Portfolio UID", "Materialized canonical ms-markets Portfolio identity."),
    )
    scheduled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        info=_info(
            "Scheduled",
            "Whether the scheduled run of the shared portfolio Job includes this configuration.",
        ),
    )
    series_storage: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="provider",
        server_default="markets",
        info=_info(
            "Series Storage",
            "Where this configuration's time series live: provider (this connector's "
            "binance-connectors instances) or markets (the ms-markets core tables, until "
            "`portfolio move-series` copies its history; ms-markets ADR 0047).",
        ),
    )
    job_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        info=_info(
            "Job UID",
            "Retired: the dedicated Job of the former one-Job-per-configuration design.",
        ),
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        info=_info("Created At", "UTC creation timestamp."),
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        info=_info("Updated At", "UTC timestamp of the latest configuration change."),
    )


class BinanceMarketCapSignalConfiguration(MarketsMetaTableRow):
    model_config = ConfigDict(extra="ignore", frozen=True)
    __table__: ClassVar[type[BinanceMarketCapSignalConfigurationTable]] = (
        BinanceMarketCapSignalConfigurationTable
    )
    __required_tables__: ClassVar[list[type[MarketsBase]]] = [
        AssetUniverseTable,
        DerivedUniverseTable,
        BinanceMarketCapSignalConfigurationTable,
    ]

    name: str
    description: str | None
    universe_uid: uuid.UUID
    derived_universe_uid: uuid.UUID | None = None
    weighting_method: WeightingMethod
    maximum_forward_fill_seconds: int
    scheduled: bool
    series_storage: SeriesStorage = SERIES_STORAGE_MARKETS
    created_at: dt.datetime
    updated_at: dt.datetime


class PortfolioRebalanceConfiguration(MarketsMetaTableRow):
    model_config = ConfigDict(extra="ignore", frozen=True)
    __table__: ClassVar[type[PortfolioRebalanceConfigurationTable]] = (
        PortfolioRebalanceConfigurationTable
    )
    __required_tables__: ClassVar[list[type[MarketsBase]]] = [PortfolioRebalanceConfigurationTable]

    name: str
    description: str | None
    strategy: RebalanceStrategy
    calendar_identifier: str
    session_label: str
    rebalance_event: RebalanceEvent
    event_offset_seconds: int
    rebalance_cadence: RebalanceCadence
    rebalance_weekday: int
    created_at: dt.datetime
    updated_at: dt.datetime


class BinanceMarketCapPortfolioConfiguration(MarketsMetaTableRow):
    model_config = ConfigDict(extra="ignore", frozen=True)
    __table__: ClassVar[type[BinanceMarketCapPortfolioConfigurationTable]] = (
        BinanceMarketCapPortfolioConfigurationTable
    )
    # Own tables only: the quote Asset and the Portfolio it references are Markets registries.
    __required_tables__: ClassVar[list[type[MarketsBase]]] = [
        BinanceMarketCapSignalConfigurationTable,
        BinanceBarsConfigurationTable,
        PortfolioRebalanceConfigurationTable,
        BinanceMarketCapPortfolioConfigurationTable,
    ]

    name: str
    description: str | None
    signal_configuration_uid: uuid.UUID
    bars_configuration_uid: uuid.UUID
    rebalance_configuration_uid: uuid.UUID
    valuation_quote_asset_uid: uuid.UUID
    exposure_type: PortfolioExposureType
    initial_nav: float | None
    upsample_frequency_id: str
    intraday_bar_interpolation_rule: str
    valuation_column: str
    valuation_maximum_staleness_seconds: int
    fail_on_missing_prices: bool
    commission_fee: float
    portfolio_uid: uuid.UUID | None
    scheduled: bool
    series_storage: SeriesStorage = SERIES_STORAGE_MARKETS
    created_at: dt.datetime
    updated_at: dt.datetime


def _start_runtime() -> Any:
    from src.assets.msm_runtime import create_portfolio_markets_runtime

    return create_portfolio_markets_runtime()


def _name(value: str, *, label: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{label} must not be empty.")
    if len(normalized) > 255:
        raise ValueError(f"{label} must be at most 255 characters.")
    return normalized


def _description(value: str | None) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _nonempty(value: str, *, label: str, maximum: int) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{label} must not be empty.")
    if len(normalized) > maximum:
        raise ValueError(f"{label} must be at most {maximum} characters.")
    return normalized


def _positive_seconds(value: int, *, label: str) -> int:
    normalized = int(value)
    if normalized <= 0:
        raise ValueError(f"{label} must be positive.")
    return normalized


def normalize_weighting_method(value: str) -> WeightingMethod:
    normalized = str(value or "").strip().lower()
    if normalized not in WEIGHTING_METHODS:
        raise ValueError("weighting_method must be 'market_cap'.")
    return normalized  # type: ignore[return-value]


def normalize_rebalance_strategy(value: str) -> RebalanceStrategy:
    normalized = str(value or "").strip().lower()
    if normalized not in REBALANCE_STRATEGIES:
        raise ValueError("strategy must be 'calendar_event_signal'.")
    return normalized  # type: ignore[return-value]


def normalize_rebalance_event(value: str) -> RebalanceEvent:
    normalized = str(value or "").strip().lower()
    if normalized not in REBALANCE_EVENTS:
        raise ValueError("rebalance_event must be market_open or market_close.")
    return normalized  # type: ignore[return-value]


def normalize_rebalance_cadence(value: str) -> RebalanceCadence:
    normalized = str(value or "").strip().lower()
    if normalized not in REBALANCE_CADENCES:
        raise ValueError("rebalance_cadence must be every_session or weekly.")
    return normalized  # type: ignore[return-value]


def normalize_portfolio_exposure_type(value: str) -> PortfolioExposureType:
    normalized = str(value or "").strip().lower()
    if normalized not in PORTFOLIO_EXPOSURE_TYPES:
        raise ValueError("exposure_type must be spot_currency or usdm_perpetual.")
    return normalized  # type: ignore[return-value]


def normalize_initial_nav(
    value: float | None,
    *,
    exposure_type: PortfolioExposureType,
) -> float | None:
    if value is None:
        if exposure_type == "usdm_perpetual":
            raise ValueError("initial_nav is required for usdm_perpetual portfolios.")
        return None
    normalized = float(value)
    if not math.isfinite(normalized) or normalized <= 0:
        raise ValueError("initial_nav must be finite and strictly positive.")
    return normalized


def _phase_one(value: str, *, label: str, expected: str, maximum: int) -> str:
    normalized = _nonempty(value, label=label, maximum=maximum)
    if normalized != expected:
        raise ValueError(f"Version one requires {label}={expected!r}.")
    return normalized


def validate_signal_references(*, universe_uid: uuid.UUID) -> None:
    from src.universes import get_asset_universe, get_universe_source

    universe = get_asset_universe(universe_uid)
    if universe is None:
        raise LookupError(f"Asset Universe {universe_uid!s} does not exist.")
    if universe.is_locked:
        raise ValueError(f"Asset Universe {universe_uid!s} is locked.")
    source = get_universe_source(universe.source_uid)
    if source is None or not source.enabled:
        raise ValueError(f"Asset Universe {universe_uid!s} has no enabled source.")


def validate_derived_signal_reference(
    *, derived_universe_uid: uuid.UUID
) -> tuple[Any, tuple[Any, ...]]:
    from src.universes.derived_registry import (
        get_derived_universe,
        list_derived_universe_mappings,
    )

    derived = get_derived_universe(derived_universe_uid)
    if derived is None:
        raise LookupError(f"Derived Universe {derived_universe_uid!s} does not exist.")
    if derived.is_locked:
        raise ValueError(f"Derived Universe {derived_universe_uid!s} is locked.")
    validate_signal_references(universe_uid=derived.source_universe_uid)
    mappings = tuple(
        list_derived_universe_mappings(derived.uid, active_only=True)
    )
    if derived.last_materialized_at is None or not mappings:
        raise ValueError(
            f"Derived Universe {derived.uid!s} has not been materialized with target Assets."
        )
    return derived, mappings


def _create_row(model: type, values: dict[str, Any], row_type: type):
    from msm.bootstrap import resolve_runtime
    from msm.repositories.crud import create_model

    runtime = resolve_runtime(models=[model], row_model_name=row_type.__name__)
    result = create_model(runtime.context, model=model, values=values)
    rows = operation_result_rows(result)
    if not rows:
        raise RuntimeError(f"{row_type.__name__} create returned no row.")
    return row_type.model_validate(rows[0])


def create_signal_configuration(
    *,
    name: str,
    universe_uid: uuid.UUID | str | None = None,
    derived_universe_uid: uuid.UUID | str | None = None,
    description: str | None = None,
    weighting_method: str = "market_cap",
    maximum_forward_fill_seconds: int = DEFAULT_MAXIMUM_FORWARD_FILL_SECONDS,
    scheduled: bool = True,
    uid: uuid.UUID | str | None = None,
) -> BinanceMarketCapSignalConfiguration:
    _start_runtime()
    derived_id = (
        None
        if derived_universe_uid is None
        else uuid.UUID(str(derived_universe_uid))
    )
    if derived_id is not None:
        derived, _mappings = validate_derived_signal_reference(
            derived_universe_uid=derived_id
        )
        universe_id = derived.source_universe_uid
        if universe_uid is not None and uuid.UUID(str(universe_uid)) != universe_id:
            raise ValueError("universe_uid does not match the Derived Universe source.")
        if BinanceMarketCapSignalConfiguration.filter(
            derived_universe_uid=str(derived_id), limit=2
        ):
            raise ValueError(
                f"Derived Universe {derived_id!s} already has a signal configuration."
            )
    else:
        if universe_uid is None:
            raise ValueError("derived_universe_uid is required for new signal configurations.")
        universe_id = uuid.UUID(str(universe_uid))
        validate_signal_references(universe_uid=universe_id)
        if BinanceMarketCapSignalConfiguration.filter(
            universe_uid=str(universe_id), derived_universe_uid=None, limit=2
        ):
            raise ValueError(
                f"Asset Universe {universe_id!s} already has a legacy signal configuration."
            )
    now = utc_now()
    row = _create_row(
        BinanceMarketCapSignalConfigurationTable,
        {
            "uid": uuid.UUID(str(uid)) if uid is not None else new_markets_uid(),
            "name": _name(name, label="Signal configuration name"),
            "description": _description(description),
            "universe_uid": universe_id,
            "derived_universe_uid": derived_id,
            "weighting_method": normalize_weighting_method(weighting_method),
            "maximum_forward_fill_seconds": _positive_seconds(
                maximum_forward_fill_seconds, label="maximum_forward_fill_seconds"
            ),
            "scheduled": bool(scheduled),
            # A new signal has no history in the core table: it starts in this connector's
            # instance (ms-markets ADR 0047).
            "series_storage": SERIES_STORAGE_PROVIDER,
            "created_at": now,
            "updated_at": now,
        },
        BinanceMarketCapSignalConfiguration,
    )
    ensure_signal_metadata(row)
    return row


def get_signal_configuration(
    configuration_uid: uuid.UUID | str,
) -> BinanceMarketCapSignalConfiguration | None:
    _start_runtime()
    return BinanceMarketCapSignalConfiguration.get_by_uid(configuration_uid)


def list_signal_configurations(
    *,
    limit: int = 25,
    offset: int = 0,
    search: str | None = None,
    ordering: str = "name",
) -> tuple[list[BinanceMarketCapSignalConfiguration], int]:
    return _list_rows(
        table=BinanceMarketCapSignalConfigurationTable,
        row_type=BinanceMarketCapSignalConfiguration,
        limit=limit,
        offset=offset,
        search=search,
        ordering=ordering,
    )


def update_signal_configuration(
    configuration_uid: uuid.UUID | str,
    *,
    name: str | None = None,
    description: str | None | object = _UNSET,
    universe_uid: uuid.UUID | str | None = None,
    derived_universe_uid: uuid.UUID | str | None = None,
    weighting_method: str | None = None,
    maximum_forward_fill_seconds: int | None = None,
    scheduled: bool | None = None,
) -> BinanceMarketCapSignalConfiguration:
    current = get_signal_configuration(configuration_uid)
    if current is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    semantic_change = any(
        value is not None
        for value in (
            universe_uid,
            derived_universe_uid,
            weighting_method,
            maximum_forward_fill_seconds,
        )
    )
    if semantic_change and _signal_configuration_is_in_use(current):
        raise ValueError(
            "Signal semantic fields are immutable after observations exist or a portfolio "
            "references the configuration; create a new signal configuration."
        )
    next_derived_uid = (
        current.derived_universe_uid
        if derived_universe_uid is None
        else uuid.UUID(str(derived_universe_uid))
    )
    next_universe_uid = uuid.UUID(str(universe_uid or current.universe_uid))
    if semantic_change:
        if next_derived_uid is not None:
            derived, _mappings = validate_derived_signal_reference(
                derived_universe_uid=next_derived_uid
            )
            if universe_uid is not None and next_universe_uid != derived.source_universe_uid:
                raise ValueError("universe_uid does not match the Derived Universe source.")
            next_universe_uid = derived.source_universe_uid
        else:
            validate_signal_references(universe_uid=next_universe_uid)
    values: dict[str, Any] = {"updated_at": utc_now()}
    if name is not None:
        values["name"] = _name(name, label="Signal configuration name")
    if description is not _UNSET:
        values["description"] = _description(description if isinstance(description, str) else None)
    if universe_uid is not None:
        values["universe_uid"] = next_universe_uid
    if derived_universe_uid is not None:
        values["derived_universe_uid"] = next_derived_uid
        values["universe_uid"] = next_universe_uid
    if weighting_method is not None:
        values["weighting_method"] = normalize_weighting_method(weighting_method)
    if maximum_forward_fill_seconds is not None:
        values["maximum_forward_fill_seconds"] = _positive_seconds(
            maximum_forward_fill_seconds, label="maximum_forward_fill_seconds"
        )
    if scheduled is not None:
        values["scheduled"] = bool(scheduled)
    updated = BinanceMarketCapSignalConfiguration.update(configuration_uid, values)
    ensure_signal_metadata(updated)
    return updated


def _signal_configuration_is_in_use(
    configuration: BinanceMarketCapSignalConfiguration,
) -> bool:
    _start_runtime()
    if BinanceMarketCapPortfolioConfiguration.filter(
        signal_configuration_uid=str(configuration.uid), limit=1
    ):
        return True
    from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

    signal = build_universe_market_cap_signal(configuration)
    observation = signal.get_last_observation(dimension_filters={"signal_uid": [signal.signal_uid]})
    return observation is not None and not observation.empty


def assert_signal_configuration_deletable(
    configuration: BinanceMarketCapSignalConfiguration,
) -> None:
    """Raise before any destructive action when a Portfolio references the signal."""
    if BinanceMarketCapPortfolioConfiguration.filter(
        signal_configuration_uid=str(configuration.uid), limit=1
    ):
        raise ValueError("Signal configuration is referenced by a portfolio configuration.")


def delete_signal_configuration(configuration_uid: uuid.UUID | str) -> dict[str, Any]:
    current = get_signal_configuration(configuration_uid)
    if current is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    assert_signal_configuration_deletable(current)
    return BinanceMarketCapSignalConfiguration.delete(configuration_uid)


def ensure_signal_metadata(configuration: BinanceMarketCapSignalConfiguration) -> str:
    from msm_portfolios.data_nodes.metadata import emit_signal_metadata

    from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

    signal = build_universe_market_cap_signal(configuration)
    emit_signal_metadata(
        signal_uid=signal.signal_uid,
        signal_description=configuration.description
        or (
            f"Market-cap weights for Derived Universe "
            f"{configuration.derived_universe_uid!s}."
            if configuration.derived_universe_uid is not None
            else f"Market-cap weights for Asset Universe {configuration.universe_uid!s}."
        ),
    )
    return signal.signal_uid


def create_rebalance_configuration(
    *,
    name: str,
    description: str | None = None,
    strategy: str = "calendar_event_signal",
    calendar_identifier: str = DEFAULT_PORTFOLIO_CALENDAR_IDENTIFIER,
    session_label: str = "regular",
    rebalance_event: str = "market_close",
    event_offset_seconds: int = 0,
    rebalance_cadence: str = "every_session",
    rebalance_weekday: int = 0,
    uid: uuid.UUID | str | None = None,
) -> PortfolioRebalanceConfiguration:
    weekday = int(rebalance_weekday)
    if not 0 <= weekday <= 6:
        raise ValueError("rebalance_weekday must be between 0 and 6.")
    _start_runtime()
    now = utc_now()
    return _create_row(
        PortfolioRebalanceConfigurationTable,
        {
            "uid": uuid.UUID(str(uid)) if uid is not None else new_markets_uid(),
            "name": _name(name, label="Rebalance configuration name"),
            "description": _description(description),
            "strategy": normalize_rebalance_strategy(strategy),
            "calendar_identifier": _nonempty(
                calendar_identifier, label="calendar_identifier", maximum=255
            ),
            "session_label": _nonempty(session_label, label="session_label", maximum=64),
            "rebalance_event": normalize_rebalance_event(rebalance_event),
            "event_offset_seconds": int(event_offset_seconds),
            "rebalance_cadence": normalize_rebalance_cadence(rebalance_cadence),
            "rebalance_weekday": weekday,
            "created_at": now,
            "updated_at": now,
        },
        PortfolioRebalanceConfiguration,
    )


def get_rebalance_configuration(
    configuration_uid: uuid.UUID | str,
) -> PortfolioRebalanceConfiguration | None:
    _start_runtime()
    return PortfolioRebalanceConfiguration.get_by_uid(configuration_uid)


def list_rebalance_configurations(
    *,
    limit: int = 25,
    offset: int = 0,
    search: str | None = None,
    ordering: str = "name",
) -> tuple[list[PortfolioRebalanceConfiguration], int]:
    return _list_rows(
        table=PortfolioRebalanceConfigurationTable,
        row_type=PortfolioRebalanceConfiguration,
        limit=limit,
        offset=offset,
        search=search,
        ordering=ordering,
    )


def update_rebalance_configuration(
    configuration_uid: uuid.UUID | str, **changes: Any
) -> PortfolioRebalanceConfiguration:
    current = get_rebalance_configuration(configuration_uid)
    if current is None:
        raise LookupError(f"Rebalance configuration {configuration_uid!s} does not exist.")
    values: dict[str, Any] = {"updated_at": utc_now()}
    normalizers = {
        "strategy": normalize_rebalance_strategy,
        "rebalance_event": normalize_rebalance_event,
        "rebalance_cadence": normalize_rebalance_cadence,
    }
    for key, value in changes.items():
        if key == "name" and value is not None:
            values[key] = _name(value, label="Rebalance configuration name")
        elif key == "description":
            values[key] = _description(value)
        elif key in normalizers and value is not None:
            values[key] = normalizers[key](value)
        elif key in {"calendar_identifier", "session_label"} and value is not None:
            values[key] = _nonempty(
                value,
                label=key,
                maximum=255 if key == "calendar_identifier" else 64,
            )
        elif key == "rebalance_weekday" and value is not None:
            weekday = int(value)
            if not 0 <= weekday <= 6:
                raise ValueError("rebalance_weekday must be between 0 and 6.")
            values[key] = weekday
        elif key == "event_offset_seconds" and value is not None:
            values[key] = int(value)
    return PortfolioRebalanceConfiguration.update(configuration_uid, values)


def delete_rebalance_configuration(configuration_uid: uuid.UUID | str) -> dict[str, Any]:
    current = get_rebalance_configuration(configuration_uid)
    if current is None:
        raise LookupError(f"Rebalance configuration {configuration_uid!s} does not exist.")
    if BinanceMarketCapPortfolioConfiguration.filter(
        rebalance_configuration_uid=str(current.uid), limit=1
    ):
        raise ValueError("Rebalance configuration is referenced by a portfolio configuration.")
    return PortfolioRebalanceConfiguration.delete(configuration_uid)


def _asset_by_uid(asset_uid: uuid.UUID) -> Any | None:
    from msm.api.assets import Asset

    return Asset.get_by_uid(asset_uid)


def validate_portfolio_references(
    *,
    signal_configuration_uid: uuid.UUID,
    bars_configuration_uid: uuid.UUID,
    rebalance_configuration_uid: uuid.UUID,
    valuation_quote_asset_uid: uuid.UUID,
) -> tuple[BinanceMarketCapSignalConfiguration, Any, PortfolioRebalanceConfiguration, Any]:
    from src.market_data import resolve_bar_configuration

    signal = get_signal_configuration(signal_configuration_uid)
    if signal is None:
        raise LookupError(f"Signal configuration {signal_configuration_uid!s} does not exist.")
    bars = resolve_bar_configuration(bars_configuration_uid)
    rebalance = get_rebalance_configuration(rebalance_configuration_uid)
    if rebalance is None:
        raise LookupError(
            f"Rebalance configuration {rebalance_configuration_uid!s} does not exist."
        )
    quote_asset = _asset_by_uid(valuation_quote_asset_uid)
    if quote_asset is None:
        raise LookupError(f"Valuation quote Asset {valuation_quote_asset_uid!s} does not exist.")
    if str(getattr(quote_asset, "asset_type", "")) != "currency":
        raise ValueError("valuation_quote_asset_uid must reference an Asset of type currency.")
    normalize_rebalance_strategy(rebalance.strategy)
    return signal, bars, rebalance, quote_asset


def infer_signal_exposure_type(
    signal: BinanceMarketCapSignalConfiguration,
    *,
    valuation_quote_asset_uid: uuid.UUID | None = None,
) -> PortfolioExposureType:
    """Infer held-instrument semantics from the signal's Derived Universe."""

    if signal.derived_universe_uid is None:
        return "spot_currency"
    derived, _mappings = validate_derived_signal_reference(
        derived_universe_uid=signal.derived_universe_uid
    )
    exposure: PortfolioExposureType = (
        "usdm_perpetual"
        if derived.target_type == "usdm_perpetual"
        else "spot_currency"
    )
    if (
        exposure == "usdm_perpetual"
        and valuation_quote_asset_uid is not None
        and derived.valuation_quote_asset_uid != valuation_quote_asset_uid
    ):
        raise ValueError(
            "Portfolio valuation quote must match the Derived Universe Futures quote Asset."
        )
    return exposure


def create_portfolio_configuration(
    *,
    name: str,
    signal_configuration_uid: uuid.UUID | str,
    bars_configuration_uid: uuid.UUID | str,
    rebalance_configuration_uid: uuid.UUID | str,
    valuation_quote_asset_uid: uuid.UUID | str,
    description: str | None = None,
    exposure_type: str | None = None,
    initial_nav: float | None = None,
    upsample_frequency_id: str = "1d",
    intraday_bar_interpolation_rule: str = "ffill",
    valuation_column: str = "close",
    valuation_maximum_staleness_seconds: int = DEFAULT_VALUATION_MAXIMUM_STALENESS_SECONDS,
    fail_on_missing_prices: bool = True,
    commission_fee: float = 0.00018,
    scheduled: bool = True,
    uid: uuid.UUID | str | None = None,
) -> BinanceMarketCapPortfolioConfiguration:
    signal_uid = uuid.UUID(str(signal_configuration_uid))
    bars_uid = uuid.UUID(str(bars_configuration_uid))
    rebalance_uid = uuid.UUID(str(rebalance_configuration_uid))
    quote_uid = uuid.UUID(str(valuation_quote_asset_uid))
    if float(commission_fee) < 0:
        raise ValueError("commission_fee must be non-negative.")
    _start_runtime()
    signal, _bars, _rebalance, _quote = validate_portfolio_references(
        signal_configuration_uid=signal_uid,
        bars_configuration_uid=bars_uid,
        rebalance_configuration_uid=rebalance_uid,
        valuation_quote_asset_uid=quote_uid,
    )
    inferred_exposure_type = infer_signal_exposure_type(
        signal,
        valuation_quote_asset_uid=quote_uid,
    )
    if exposure_type is not None:
        requested_exposure_type = normalize_portfolio_exposure_type(exposure_type)
        if (
            signal.derived_universe_uid is not None
            and requested_exposure_type != inferred_exposure_type
        ):
            raise ValueError(
                "Portfolio exposure_type is owned by the Derived Universe and cannot be overridden."
            )
        if signal.derived_universe_uid is None:
            inferred_exposure_type = requested_exposure_type
    normalized_initial_nav = normalize_initial_nav(
        initial_nav,
        exposure_type=inferred_exposure_type,
    )
    now = utc_now()
    return _create_row(
        BinanceMarketCapPortfolioConfigurationTable,
        {
            "uid": uuid.UUID(str(uid)) if uid is not None else new_markets_uid(),
            "name": _name(name, label="Portfolio configuration name"),
            "description": _description(description),
            "signal_configuration_uid": signal_uid,
            "bars_configuration_uid": bars_uid,
            "rebalance_configuration_uid": rebalance_uid,
            "valuation_quote_asset_uid": quote_uid,
            "exposure_type": inferred_exposure_type,
            "initial_nav": normalized_initial_nav,
            "upsample_frequency_id": _phase_one(
                upsample_frequency_id, label="upsample_frequency_id", expected="1d", maximum=16
            ),
            "intraday_bar_interpolation_rule": _phase_one(
                intraday_bar_interpolation_rule,
                label="intraday_bar_interpolation_rule",
                expected="ffill",
                maximum=16,
            ),
            "valuation_column": _nonempty(valuation_column, label="valuation_column", maximum=64),
            "valuation_maximum_staleness_seconds": _positive_seconds(
                valuation_maximum_staleness_seconds,
                label="valuation_maximum_staleness_seconds",
            ),
            "fail_on_missing_prices": bool(fail_on_missing_prices),
            "commission_fee": float(commission_fee),
            "portfolio_uid": None,
            "scheduled": bool(scheduled),
            # A new portfolio has no history in the core tables: it starts in this connector's
            # instances (ms-markets ADR 0047).
            "series_storage": SERIES_STORAGE_PROVIDER,
            "created_at": now,
            "updated_at": now,
        },
        BinanceMarketCapPortfolioConfiguration,
    )


def get_portfolio_configuration(
    configuration_uid: uuid.UUID | str,
) -> BinanceMarketCapPortfolioConfiguration | None:
    _start_runtime()
    return BinanceMarketCapPortfolioConfiguration.get_by_uid(configuration_uid)


def list_portfolio_configurations(
    *,
    limit: int = 25,
    offset: int = 0,
    search: str | None = None,
    ordering: str = "name",
) -> tuple[list[BinanceMarketCapPortfolioConfiguration], int]:
    return _list_rows(
        table=BinanceMarketCapPortfolioConfigurationTable,
        row_type=BinanceMarketCapPortfolioConfiguration,
        limit=limit,
        offset=offset,
        search=search,
        ordering=ordering,
    )


def update_portfolio_configuration(
    configuration_uid: uuid.UUID | str, **changes: Any
) -> BinanceMarketCapPortfolioConfiguration:
    current = get_portfolio_configuration(configuration_uid)
    if current is None:
        raise LookupError(f"Portfolio configuration {configuration_uid!s} does not exist.")
    changed_semantics = [
        key
        for key, value in changes.items()
        if key in _PORTFOLIO_SEMANTIC_FIELDS
        and value is not None
        and str(value) != str(getattr(current, key))
    ]
    if current.portfolio_uid is not None and changed_semantics:
        raise ValueError(
            "Portfolio semantic fields are immutable after canonical materialization; "
            "create a new portfolio configuration. Changed fields: "
            + ", ".join(sorted(changed_semantics))
        )
    merged = current.model_dump()
    merged.update({key: value for key, value in changes.items() if value is not None})
    references = {
        "signal_configuration_uid": uuid.UUID(str(merged["signal_configuration_uid"])),
        "bars_configuration_uid": uuid.UUID(str(merged["bars_configuration_uid"])),
        "rebalance_configuration_uid": uuid.UUID(str(merged["rebalance_configuration_uid"])),
        "valuation_quote_asset_uid": uuid.UUID(str(merged["valuation_quote_asset_uid"])),
    }
    _start_runtime()
    signal, _bars, _rebalance, _quote = validate_portfolio_references(**references)
    exposure_type = infer_signal_exposure_type(
        signal,
        valuation_quote_asset_uid=references["valuation_quote_asset_uid"],
    )
    if signal.derived_universe_uid is None:
        exposure_type = normalize_portfolio_exposure_type(merged["exposure_type"])
    elif (
        "exposure_type" in changes
        and changes["exposure_type"] is not None
        and changes["exposure_type"] != exposure_type
    ):
        raise ValueError(
            "Portfolio exposure_type is owned by the Derived Universe and cannot be overridden."
        )
    initial_nav = normalize_initial_nav(
        merged.get("initial_nav"),
        exposure_type=exposure_type,
    )
    values: dict[str, Any] = {"updated_at": utc_now()}
    for key, value in changes.items():
        if key == "name" and value is not None:
            values[key] = _name(value, label="Portfolio configuration name")
        elif key == "description":
            values[key] = _description(value)
        elif key in references:
            values[key] = references[key]
        elif key == "upsample_frequency_id" and value is not None:
            values[key] = _phase_one(value, label=key, expected="1d", maximum=16)
        elif key == "intraday_bar_interpolation_rule" and value is not None:
            values[key] = _phase_one(value, label=key, expected="ffill", maximum=16)
        elif key == "exposure_type" and value is not None:
            values[key] = exposure_type
        elif key == "initial_nav":
            values[key] = initial_nav
        elif key == "valuation_column" and value is not None:
            values[key] = _nonempty(value, label=key, maximum=64)
        elif key == "valuation_maximum_staleness_seconds" and value is not None:
            values[key] = _positive_seconds(value, label=key)
        elif key == "commission_fee" and value is not None:
            if float(value) < 0:
                raise ValueError("commission_fee must be non-negative.")
            values[key] = float(value)
        elif key == "fail_on_missing_prices" and value is not None:
            values[key] = bool(value)
        elif key == "scheduled" and value is not None:
            values[key] = bool(value)
        elif key == "portfolio_uid":
            values[key] = None if value is None else uuid.UUID(str(value))
    if signal.derived_universe_uid is not None:
        values["exposure_type"] = exposure_type
    return BinanceMarketCapPortfolioConfiguration.update(configuration_uid, values)


def delete_portfolio_configuration(configuration_uid: uuid.UUID | str) -> dict[str, Any]:
    if get_portfolio_configuration(configuration_uid) is None:
        raise LookupError(f"Portfolio configuration {configuration_uid!s} does not exist.")
    return BinanceMarketCapPortfolioConfiguration.delete(configuration_uid)


def set_series_storage(
    kind: Literal["signal", "portfolio"],
    configuration_uid: uuid.UUID | str,
    series_storage: str,
) -> Any:
    """Record where a configuration's time series live; only the series cutover calls this."""

    row_type = (
        BinanceMarketCapSignalConfiguration
        if kind == "signal"
        else BinanceMarketCapPortfolioConfiguration
    )
    _start_runtime()
    return row_type.update(
        configuration_uid, {"series_storage": normalize_series_storage(series_storage)}
    )


def _list_rows(
    *,
    table: type,
    row_type: type,
    limit: int,
    offset: int,
    search: str | None,
    ordering: str,
) -> tuple[list[Any], int]:
    from msm.bootstrap import resolve_runtime
    from msm.repositories.base import compile_markets_statement, execute_markets_operation

    if not 1 <= int(limit) <= 100:
        raise ValueError("limit must be between 1 and 100.")
    if int(offset) < 0:
        raise ValueError("offset must be non-negative.")
    _start_runtime()
    runtime = resolve_runtime(models=[table], row_model_name=row_type.__name__)
    statement = select(table)
    if search:
        pattern = f"%{str(search).strip()}%"
        statement = statement.where(
            or_(table.name.ilike(pattern), table.description.ilike(pattern))
        )
    count_statement = select(func.count().label("count")).select_from(
        statement.order_by(None).subquery()
    )
    descending = ordering.startswith("-")
    key = ordering.removeprefix("-")
    columns = {"name": table.name, "updated_at": table.updated_at}
    if key not in columns:
        raise ValueError(f"Unsupported ordering {ordering!r}.")
    order = columns[key].desc() if descending else columns[key].asc()
    page_operation = compile_markets_statement(
        statement.order_by(order, table.uid.asc()).limit(limit).offset(offset),
        context=runtime.context,
        operation="select",
    )
    count_operation = compile_markets_statement(
        count_statement,
        context=runtime.context,
        operation="select",
    )
    rows = [
        row_type.model_validate(row)
        for row in operation_result_rows(
            execute_markets_operation(page_operation, context=runtime.context)
        )
    ]
    count_rows = operation_result_rows(
        execute_markets_operation(count_operation, context=runtime.context)
    )
    return rows, int(count_rows[0].get("count", 0)) if count_rows else 0


def _scheduled_rows(*, table: type, row_type: type) -> list[Any]:
    from msm.bootstrap import resolve_runtime
    from msm.repositories.base import compile_markets_statement, execute_markets_operation

    _start_runtime()
    runtime = resolve_runtime(models=[table], row_model_name=row_type.__name__)
    operation = compile_markets_statement(
        select(table).where(table.scheduled.is_(True)).order_by(table.name.asc(), table.uid.asc()),
        context=runtime.context,
        operation="select",
    )
    return [
        row_type.model_validate(row)
        for row in operation_result_rows(
            execute_markets_operation(operation, context=runtime.context)
        )
    ]


def scheduled_signal_configurations() -> list[BinanceMarketCapSignalConfiguration]:
    """Return every signal configuration the signal Job's scheduled run includes."""
    return _scheduled_rows(
        table=BinanceMarketCapSignalConfigurationTable,
        row_type=BinanceMarketCapSignalConfiguration,
    )


def scheduled_portfolio_configurations() -> list[BinanceMarketCapPortfolioConfiguration]:
    """Return every portfolio configuration the portfolio Job's scheduled run includes."""
    return _scheduled_rows(
        table=BinanceMarketCapPortfolioConfigurationTable,
        row_type=BinanceMarketCapPortfolioConfiguration,
    )


def signal_configurations_by_uids(
    configuration_uids: Sequence[uuid.UUID | str],
) -> dict[str, BinanceMarketCapSignalConfiguration]:
    return _rows_by_uids(
        table=BinanceMarketCapSignalConfigurationTable,
        row_type=BinanceMarketCapSignalConfiguration,
        configuration_uids=configuration_uids,
    )


def rebalance_configurations_by_uids(
    configuration_uids: Sequence[uuid.UUID | str],
) -> dict[str, PortfolioRebalanceConfiguration]:
    return _rows_by_uids(
        table=PortfolioRebalanceConfigurationTable,
        row_type=PortfolioRebalanceConfiguration,
        configuration_uids=configuration_uids,
    )


def _rows_by_uids(
    *, table: type, row_type: type, configuration_uids: Sequence[uuid.UUID | str]
) -> dict[str, Any]:
    from msm.bootstrap import resolve_runtime
    from msm.repositories.base import compile_markets_statement, execute_markets_operation

    normalized = list(dict.fromkeys(uuid.UUID(str(value)) for value in configuration_uids))
    if not normalized:
        return {}
    _start_runtime()
    runtime = resolve_runtime(models=[table], row_model_name=row_type.__name__)
    operation = compile_markets_statement(
        select(table).where(table.uid.in_(normalized)),
        context=runtime.context,
        operation="select",
    )
    rows = [
        row_type.model_validate(row)
        for row in operation_result_rows(
            execute_markets_operation(operation, context=runtime.context)
        )
    ]
    return {str(row.uid): row for row in rows}


def project_portfolio_configuration_models() -> list[type[MarketsBase]]:
    return [
        BinanceMarketCapSignalConfigurationTable,
        PortfolioRebalanceConfigurationTable,
        BinanceMarketCapPortfolioConfigurationTable,
    ]


__all__ = [
    "BinanceMarketCapPortfolioConfiguration",
    "PORTFOLIO_EXPOSURE_TYPES",
    "PortfolioExposureType",
    "BinanceMarketCapPortfolioConfigurationTable",
    "BinanceMarketCapSignalConfiguration",
    "BinanceMarketCapSignalConfigurationTable",
    "DEFAULT_MAXIMUM_FORWARD_FILL_SECONDS",
    "DEFAULT_PORTFOLIO_CALENDAR_IDENTIFIER",
    "DEFAULT_VALUATION_MAXIMUM_STALENESS_SECONDS",
    "PortfolioRebalanceConfiguration",
    "PortfolioRebalanceConfigurationTable",
    "create_portfolio_configuration",
    "create_rebalance_configuration",
    "create_signal_configuration",
    "delete_portfolio_configuration",
    "delete_rebalance_configuration",
    "delete_signal_configuration",
    "ensure_signal_metadata",
    "get_portfolio_configuration",
    "get_rebalance_configuration",
    "get_signal_configuration",
    "list_portfolio_configurations",
    "list_rebalance_configurations",
    "list_signal_configurations",
    "normalize_initial_nav",
    "normalize_portfolio_exposure_type",
    "normalize_rebalance_cadence",
    "normalize_rebalance_event",
    "normalize_rebalance_strategy",
    "normalize_weighting_method",
    "project_portfolio_configuration_models",
    "rebalance_configurations_by_uids",
    "scheduled_portfolio_configurations",
    "scheduled_signal_configurations",
    "set_series_storage",
    "signal_configurations_by_uids",
    "update_portfolio_configuration",
    "update_rebalance_configuration",
    "update_signal_configuration",
    "validate_market_cap_table_uid",
    "validate_portfolio_references",
    "validate_signal_references",
]
