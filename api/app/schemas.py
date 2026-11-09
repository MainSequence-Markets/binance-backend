from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from msm.api.http import (
    BulkActionExecutionRequest,
    BulkActionExplicitSelection,
    ObservableOperation,
    OperationError,
    OperationStep,
    ResourceDiscovery,
    ResourcePageInfo,
)
from msm.api.http import (
    ResourceCollection as MarketsResourceCollection,
)
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from src.account import BINANCE_ACCOUNT_FAMILIES
from src.registration.single_asset import (
    COINM_FUTURE_ASSET_CLASS,
    OPTION_ASSET_CLASS,
    SPOT_ASSET_CLASS,
    USDM_DELIVERY_FUTURE_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS,
)
from src.universes.sources import (
    normalize_currency_symbols,
    normalize_excluded_currency_symbols,
)

AssetClass = Literal[
    "spot",
    "option",
    "usdm-future",
    "usdm-delivery-future",
    "coinm-future",
]
AccountFamily = Literal["spot", "usdm_futures"]


class HealthResponse(BaseModel):
    status: Literal["ok"]


class CapabilitySummary(BaseModel):
    key: str
    name: str
    purpose: str
    contents: list[str]
    actions: list[str]
    surfaces: list[str]
    availability: Literal["available", "partial"]


class CapabilityCatalogResponse(BaseModel):
    capabilities: list[CapabilitySummary]


class ProjectConfigurationResponse(BaseModel):
    api_version: str
    provider: Literal["binance"] = "binance"
    ms_markets_version: str
    supported_account_families: list[str]
    supported_asset_classes: list[str]
    request_user_uid: str | None = None
    registered_account_count: int = 0
    registered_asset_count: int = 0


class PageInfo(ResourcePageInfo):
    """Binance schema name for the shared collection page contract."""


class ResourceCollection(MarketsResourceCollection[dict[str, Any]]):
    """Binance schema name for the shared resource collection contract."""

    page_info: PageInfo = Field(alias="pageInfo")


class ResourceDiscoveryResponse(ResourceDiscovery):
    """Binance schema name for the shared resource discovery contract."""


# Binance credentials arrive as the values themselves (ADR 0021). ``SecretStr`` keeps them out of
# ``repr``, logs and error bodies; the service stores them in the application-encrypted columns of
# the account's detail row and the API never returns them.
_CREDENTIAL_MAX_LENGTH = 512


class AccountRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_name: str | None = Field(default=None, max_length=255)
    account_family: AccountFamily = "spot"
    environment: Literal["live"] = "live"
    api_key: SecretStr = Field(min_length=1, max_length=_CREDENTIAL_MAX_LENGTH)
    api_secret: SecretStr = Field(min_length=1, max_length=_CREDENTIAL_MAX_LENGTH)


class AccountUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_name: str | None = Field(default=None, min_length=1, max_length=255)
    api_key: SecretStr | None = Field(default=None, min_length=1, max_length=_CREDENTIAL_MAX_LENGTH)
    api_secret: SecretStr | None = Field(
        default=None, min_length=1, max_length=_CREDENTIAL_MAX_LENGTH
    )
    account_is_active: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> AccountUpdateRequest:
        if all(getattr(self, field_name) is None for field_name in self.__class__.model_fields):
            raise ValueError("At least one mutable account field must be provided.")
        if (self.api_key is None) != (self.api_secret is None):
            raise ValueError("api_key and api_secret must be replaced together.")
        return self


class AccountOwnerResponse(BaseModel):
    """Who an account belongs to (ADR 0022): ``(uid, uid)`` for a Main Sequence user, or the
    gateway application's workload User UID and its opaque person id for an external person."""

    model_config = ConfigDict(extra="forbid")

    gateway_uid: str
    user_uid: str


class AccountResponse(BaseModel):
    """A registered account. It never carries a credential, only the key's fingerprint."""

    model_config = ConfigDict(extra="ignore")

    uid: str
    account_uid: str
    unique_identifier: str
    account_name: str
    account_family: str
    is_paper: bool
    account_is_active: bool
    api_key_fingerprint: str | None = None
    has_credentials: bool = False
    credentials_updated_at: Any | None = None
    credentials_updated_by_user_uid: str | None = None
    # Null for a registration whose owner was never recorded, or a removed one (ADR 0022).
    owner: AccountOwnerResponse | None = None
    can_trade: bool | None = None
    snapshot_time: Any | None = None


class BulkSelection(BulkActionExplicitSelection):
    """Binance actions currently support explicit selection only."""


class BulkActionRequest(BulkActionExecutionRequest):
    selection: BulkSelection
    options: dict[str, Any] = Field(default_factory=dict)


class AssetRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_class: AssetClass
    symbols: list[str] = Field(min_length=1)
    attach_pricing_details: bool = False
    timeout: float = Field(default=30.0, gt=0, le=300.0)

    @model_validator(mode="after")
    def normalize_symbols(self) -> AssetRegistrationRequest:
        normalized = [symbol.strip().upper() for symbol in self.symbols if symbol.strip()]
        self.symbols = list(dict.fromkeys(normalized))
        if not self.symbols:
            raise ValueError("At least one exact Binance symbol must be provided.")
        return self


class AssetRegistrationPlanResponse(BaseModel):
    request: AssetRegistrationRequest
    can_register: bool
    results: list[dict[str, Any]]
    blockers: list[str]


class AssetRegistrationExecuteResponse(BaseModel):
    request: AssetRegistrationRequest
    results: list[dict[str, Any]]
    created_asset_count: int
    existing_asset_count: int


class AssetRegistrationOperationStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["plan", "execute"]
    request: AssetRegistrationRequest


class AssetRegistrationStepResponse(OperationStep):
    """Provider-named specialization of a shared observable-operation step."""


class AssetRegistrationOperationError(OperationError):
    """Provider-named specialization of a shared operation error."""


class AssetRegistrationOperationResponse(
    ObservableOperation[AssetRegistrationRequest, dict[str, Any]]
):
    action: Literal["plan", "execute"]
    steps: list[AssetRegistrationStepResponse]
    error: AssetRegistrationOperationError | None = None


class HoldingsCaptureRequest(BaseModel):
    """Holdings capture has no relaxations; complete asset registration is mandatory."""

    model_config = ConfigDict(extra="forbid")


class HoldingsCaptureResponse(BaseModel):
    account_uid: str
    holdings_set_uid: str | None
    time_index: Any
    holdings_rows: int
    unresolved_symbols: list[str]


# The account sync types belong in ``msm.api.http`` (mainsequence-projects/MainSequenceMarkets#44).
# Until ms-markets ships them they are defined here with the same fields; import them from there
# once it does.


class AccountSyncRequest(BaseModel):
    """What an ``account_sync`` operation syncs. The endpoint takes no body."""

    model_config = ConfigDict(extra="forbid")

    account_uid: str


class AccountSyncResult(BaseModel):
    """The holdings snapshot an ``account_sync`` operation published into ms-markets."""

    model_config = ConfigDict(extra="forbid")

    account_uid: str
    holdings_set_uid: str | None
    time_index: dt.datetime
    holdings_rows: int
    extra: dict[str, Any] = Field(default_factory=dict)


class AccountSyncOperationResponse(ObservableOperation[AccountSyncRequest, AccountSyncResult]):
    action: Literal["account_sync"]


class UniverseSourceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    source_kind: Literal["market_cap"] = "market_cap"
    provider: Literal["coinlore"] = "coinlore"
    top_n: int = Field(gt=0, le=2000)
    denomination: Literal["USD"] = "USD"
    exclude_stablecoins: bool = True
    excluded_currency_symbols: list[str] = Field(default_factory=list, max_length=2000)
    enabled: bool = True

    @field_validator("excluded_currency_symbols")
    @classmethod
    def normalize_currency_exclusions(cls, value: list[str]) -> list[str]:
        return list(normalize_excluded_currency_symbols(value))


class UniverseSourceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    source_kind: Literal["market_cap"] | None = None
    provider: Literal["coinlore"] | None = None
    top_n: int | None = Field(default=None, gt=0, le=2000)
    denomination: Literal["USD"] | None = None
    exclude_stablecoins: bool | None = None
    excluded_currency_symbols: list[str] | None = Field(default=None, max_length=2000)
    enabled: bool | None = None

    @field_validator("excluded_currency_symbols")
    @classmethod
    def normalize_currency_exclusions(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return list(normalize_excluded_currency_symbols(value))

    @model_validator(mode="after")
    def require_change(self) -> UniverseSourceUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one universe-source field must be provided.")
        return self


class UniverseSourceResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    uid: str
    name: str
    source_kind: str
    provider: str
    top_n: int
    denomination: str
    exclude_stablecoins: bool
    excluded_currency_symbols: list[str]
    enabled: bool
    created_at: dt.datetime
    updated_at: dt.datetime


class UniverseSourcePreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: UniverseSourceResponse
    plan_summary: dict[str, Any]
    has_blockers: bool


class UniverseCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    source_kind: Literal["market_cap"] = "market_cap"
    provider: Literal["coinlore"] = "coinlore"
    top_n: int = Field(gt=0, le=2000)
    denomination: Literal["USD"] = "USD"
    exclude_stablecoins: bool = True
    excluded_currency_symbols: list[str] = Field(default_factory=list, max_length=2000)

    @field_validator("excluded_currency_symbols")
    @classmethod
    def normalize_currency_exclusions(cls, value: list[str]) -> list[str]:
        return list(normalize_excluded_currency_symbols(value))


class UniverseUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    is_locked: bool | None = None
    currency_symbols: list[str] | None = Field(default=None, min_length=1, max_length=2000)

    @field_validator("currency_symbols")
    @classmethod
    def normalize_stablecoin_symbols(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return list(normalize_currency_symbols(value))

    @model_validator(mode="after")
    def require_change(self) -> UniverseUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one Asset Universe field must be provided.")
        return self


class UniverseResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    uid: str
    source_uid: str
    asset_category_uid: str
    display_name: str
    name: str
    source_kind: str
    provider: str
    top_n: int
    denomination: str
    exclude_stablecoins: bool
    excluded_currency_symbols: list[str]
    is_locked: bool
    asset_count: int
    asset_category: dict[str, Any]
    created_at: dt.datetime
    updated_at: dt.datetime


class DerivedUniverseCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    source_universe_uid: str = Field(min_length=1)
    target_type: Literal["base_currency", "usdm_perpetual"]
    valuation_quote_asset_uid: str | None = None

    @model_validator(mode="after")
    def validate_target(self) -> DerivedUniverseCreateRequest:
        if self.target_type == "usdm_perpetual" and not self.valuation_quote_asset_uid:
            raise ValueError("usdm_perpetual requires valuation_quote_asset_uid.")
        if self.target_type == "base_currency" and self.valuation_quote_asset_uid is not None:
            raise ValueError("base_currency does not accept valuation_quote_asset_uid.")
        return self


class DerivedUniverseUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    is_locked: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> DerivedUniverseUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one Derived Universe field must be provided.")
        return self


class DerivedUniverseResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    uid: str
    name: str
    display_name: str
    source_universe_uid: str
    target_type: Literal["base_currency", "usdm_perpetual"]
    valuation_quote_asset_uid: str | None
    asset_category_uid: str
    asset_count: int
    mapping_count: int
    asset_category: dict[str, Any]
    is_locked: bool
    last_materialized_at: dt.datetime | None
    created_at: dt.datetime
    updated_at: dt.datetime


class JobRunFailureResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal["job_run_failed"]
    message: str
    retryable: bool = False


class JobRunStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uid: str
    job_uid: str
    job_name: str
    configuration_uid: str | None
    status: str
    execution_start: dt.datetime | None
    execution_end: dt.datetime | None
    commit_hash: str | None
    runtime_image_uid: str | None
    runtime_image_digest: str | None
    command_args: list[str]
    logs_url: str | None
    error: JobRunFailureResponse | None


SUPPORTED_ACCOUNT_FAMILIES = list(BINANCE_ACCOUNT_FAMILIES)
SUPPORTED_ASSET_CLASSES = [
    SPOT_ASSET_CLASS,
    OPTION_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS,
    USDM_DELIVERY_FUTURE_ASSET_CLASS,
    COINM_FUTURE_ASSET_CLASS,
]
