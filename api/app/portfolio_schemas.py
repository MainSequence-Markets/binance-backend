"""HTTP contracts for Universe-backed Binance market-cap portfolios."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class JobSettingsRequest(BaseModel):
    """Operational settings written directly to the Main Sequence Job."""

    model_config = ConfigDict(extra="forbid")

    schedule_type: Literal["interval", "crontab"]
    schedule_every: int | None = Field(default=None, gt=0)
    schedule_period: Literal["seconds", "minutes", "hours", "days"] | None = None
    schedule_expression: str | None = Field(default=None, max_length=128)
    schedule_timezone: str | None = Field(default=None, min_length=1, max_length=64)
    schedule_start_time: dt.datetime | None = None
    cpu_request: str = "0.25"
    memory_request: str = "0.5"
    max_runtime_seconds: int = Field(default=3600, gt=0)
    spot: bool = False

    @model_validator(mode="after")
    def validate_schedule_shape(self) -> "JobSettingsRequest":
        if self.schedule_type == "interval":
            if self.schedule_every is None or self.schedule_period is None:
                raise ValueError("interval schedule requires schedule_every and schedule_period.")
            if self.schedule_expression is not None or self.schedule_timezone is not None:
                raise ValueError("interval schedule forbids cron expression and timezone.")
        elif (
            not self.schedule_expression
            or self.schedule_every is not None
            or self.schedule_period is not None
        ):
            raise ValueError(
                "crontab schedule requires schedule_expression and forbids interval fields."
            )
        return self


class SignalJobCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    universe_uid: str = Field(min_length=1)
    weighting_method: Literal["market_cap"] = "market_cap"
    maximum_forward_fill_seconds: int = Field(default=172_800, gt=0)
    job: JobSettingsRequest


class SignalJobUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    universe_uid: str | None = None
    weighting_method: Literal["market_cap"] | None = None
    maximum_forward_fill_seconds: int | None = Field(default=None, gt=0)
    job: JobSettingsRequest | None = None

    @model_validator(mode="after")
    def require_change(self) -> "SignalJobUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one signal Job field must be provided.")
        return self


class RebalanceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    strategy: Literal["calendar_event_signal"] = "calendar_event_signal"
    calendar_identifier: str = Field(default="CRYPTO_24_7", min_length=1, max_length=255)
    session_label: str = Field(default="regular", min_length=1, max_length=64)
    rebalance_event: Literal["market_open", "market_close"] = "market_close"
    event_offset_seconds: int = 0
    rebalance_cadence: Literal["every_session", "weekly"] = "every_session"
    rebalance_weekday: int = Field(default=0, ge=0, le=6)


class RebalanceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    strategy: Literal["calendar_event_signal"] | None = None
    calendar_identifier: str | None = Field(default=None, min_length=1, max_length=255)
    session_label: str | None = Field(default=None, min_length=1, max_length=64)
    rebalance_event: Literal["market_open", "market_close"] | None = None
    event_offset_seconds: int | None = None
    rebalance_cadence: Literal["every_session", "weekly"] | None = None
    rebalance_weekday: int | None = Field(default=None, ge=0, le=6)

    @model_validator(mode="after")
    def require_change(self) -> "RebalanceUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one rebalance field must be provided.")
        return self


class PortfolioCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    signal_configuration_uid: str = Field(min_length=1)
    bars_configuration_uid: str = Field(min_length=1)
    rebalance_configuration_uid: str = Field(min_length=1)
    valuation_quote_asset_uid: str = Field(min_length=1)
    exposure_type: Literal["spot_currency", "usdm_perpetual"] = "spot_currency"
    initial_nav: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    upsample_frequency_id: Literal["1d"] = "1d"
    intraday_bar_interpolation_rule: Literal["ffill"] = "ffill"
    valuation_column: str = Field(default="close", min_length=1, max_length=64)
    valuation_maximum_staleness_seconds: int = Field(default=86_400, gt=0)
    fail_on_missing_prices: bool = True
    commission_fee: float = Field(default=0.00018, ge=0)
    job: JobSettingsRequest

    @model_validator(mode="after")
    def validate_position_accounting(self) -> "PortfolioCreateRequest":
        if self.exposure_type == "usdm_perpetual" and self.initial_nav is None:
            raise ValueError("usdm_perpetual portfolios require initial_nav.")
        return self


class PortfolioUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    signal_configuration_uid: str | None = None
    bars_configuration_uid: str | None = None
    rebalance_configuration_uid: str | None = None
    valuation_quote_asset_uid: str | None = None
    exposure_type: Literal["spot_currency", "usdm_perpetual"] | None = None
    initial_nav: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    upsample_frequency_id: Literal["1d"] | None = None
    intraday_bar_interpolation_rule: Literal["ffill"] | None = None
    valuation_column: str | None = Field(default=None, min_length=1, max_length=64)
    valuation_maximum_staleness_seconds: int | None = Field(default=None, gt=0)
    fail_on_missing_prices: bool | None = None
    commission_fee: float | None = Field(default=None, ge=0)
    job: JobSettingsRequest | None = None

    @model_validator(mode="after")
    def require_change(self) -> "PortfolioUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one portfolio field must be provided.")
        return self


class BarConfigurationCreateRequest(BaseModel):
    """Create a domain profile that internally selects one shared Binance bars table."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    enabled: bool = True
    bar_kind: Literal["trade_time"] = "trade_time"
    frequency_id: Literal["1d"] = "1d"


class BarConfigurationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    enabled: bool | None = None
    bar_kind: Literal["trade_time"] | None = None
    frequency_id: Literal["1d"] | None = None

    @model_validator(mode="after")
    def require_change(self) -> "BarConfigurationUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one bar-configuration field must be provided.")
        return self


class BarConfigurationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uid: str
    name: str
    description: str | None
    enabled: bool
    bar_kind: Literal["trade_time"]
    frequency_id: Literal["1d"]
    created_at: dt.datetime
    updated_at: dt.datetime


class BarConfigurationResolutionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    configuration: BarConfigurationResponse
    dataset_identifier: str
    cadence: str
    columns: list[str]


__all__ = [
    "BarConfigurationCreateRequest",
    "BarConfigurationResolutionResponse",
    "BarConfigurationResponse",
    "BarConfigurationUpdateRequest",
    "JobSettingsRequest",
    "PortfolioCreateRequest",
    "PortfolioUpdateRequest",
    "RebalanceCreateRequest",
    "RebalanceUpdateRequest",
    "SignalJobCreateRequest",
    "SignalJobUpdateRequest",
]
