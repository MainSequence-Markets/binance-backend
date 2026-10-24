"""HTTP contracts for Universe-backed Binance market-cap portfolios."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

WORKFLOW_OWNED_JOB_SETTINGS = (
    "Job schedule and compute are declared in .mainsequence/workflows/binance-connectors-api.yaml "
    "(ADR 0018); `scheduled` decides whether the Job's scheduled run includes this configuration."
)


class _ConfigurationRequest(BaseModel):
    """Reject the retired nested `job` settings with an explicit message."""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def reject_job_settings(cls, data: Any) -> Any:
        if isinstance(data, dict) and "job" in data:
            raise ValueError(WORKFLOW_OWNED_JOB_SETTINGS)
        return data


class SignalJobCreateRequest(_ConfigurationRequest):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    derived_universe_uid: str = Field(min_length=1)
    weighting_method: Literal["market_cap"] = "market_cap"
    maximum_forward_fill_seconds: int = Field(default=172_800, gt=0)
    scheduled: bool = True


class SignalJobUpdateRequest(_ConfigurationRequest):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    derived_universe_uid: str | None = None
    weighting_method: Literal["market_cap"] | None = None
    maximum_forward_fill_seconds: int | None = Field(default=None, gt=0)
    scheduled: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> "SignalJobUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one signal configuration field must be provided.")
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


class PortfolioCreateRequest(_ConfigurationRequest):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    signal_configuration_uid: str = Field(min_length=1)
    bars_configuration_uid: str = Field(min_length=1)
    rebalance_configuration_uid: str = Field(min_length=1)
    valuation_quote_asset_uid: str = Field(min_length=1)
    initial_nav: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    upsample_frequency_id: Literal["1d"] = "1d"
    intraday_bar_interpolation_rule: Literal["ffill"] = "ffill"
    valuation_column: str = Field(default="close", min_length=1, max_length=64)
    valuation_maximum_staleness_seconds: int = Field(default=86_400, gt=0)
    fail_on_missing_prices: bool = True
    commission_fee: float = Field(default=0.00018, ge=0)
    scheduled: bool = True


class PortfolioUpdateRequest(_ConfigurationRequest):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    signal_configuration_uid: str | None = None
    bars_configuration_uid: str | None = None
    rebalance_configuration_uid: str | None = None
    valuation_quote_asset_uid: str | None = None
    initial_nav: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    upsample_frequency_id: Literal["1d"] | None = None
    intraday_bar_interpolation_rule: Literal["ffill"] | None = None
    valuation_column: str | None = Field(default=None, min_length=1, max_length=64)
    valuation_maximum_staleness_seconds: int | None = Field(default=None, gt=0)
    fail_on_missing_prices: bool | None = None
    commission_fee: float | None = Field(default=None, ge=0)
    scheduled: bool | None = None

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
    "PortfolioCreateRequest",
    "PortfolioUpdateRequest",
    "RebalanceCreateRequest",
    "RebalanceUpdateRequest",
    "SignalJobCreateRequest",
    "SignalJobUpdateRequest",
    "WORKFLOW_OWNED_JOB_SETTINGS",
]
