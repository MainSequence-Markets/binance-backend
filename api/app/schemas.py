from __future__ import annotations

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
from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.account import BINANCE_ACCOUNT_FAMILIES
from src.registration.single_asset import (
    COINM_FUTURE_ASSET_CLASS,
    OPTION_ASSET_CLASS,
    SPOT_ASSET_CLASS,
    USDM_DELIVERY_FUTURE_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS,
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


class AccountRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_name: str | None = Field(default=None, max_length=255)
    account_family: AccountFamily = "spot"
    environment: Literal["live"] = "live"
    api_key_secret_name: str = Field(min_length=1, max_length=255)
    api_secret_secret_name: str = Field(min_length=1, max_length=255)


class AccountUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_name: str | None = Field(default=None, min_length=1, max_length=255)
    api_key_secret_name: str | None = Field(default=None, min_length=1, max_length=255)
    api_secret_secret_name: str | None = Field(default=None, min_length=1, max_length=255)
    account_is_active: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> AccountUpdateRequest:
        if all(getattr(self, field_name) is None for field_name in self.__class__.model_fields):
            raise ValueError("At least one mutable account field must be provided.")
        return self


class AccountResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    uid: str
    account_uid: str
    unique_identifier: str
    account_name: str
    account_family: str
    is_paper: bool
    account_is_active: bool
    api_key_secret_name: str | None = None
    api_secret_secret_name: str | None = None
    can_trade: bool | None = None
    snapshot_time: Any | None = None


class SecretReferenceResponse(BaseModel):
    """Safe Secret metadata exposed to credential-reference pickers."""

    model_config = ConfigDict(extra="forbid")

    name: str


class SecretReferenceCollectionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[SecretReferenceResponse]
    pageInfo: PageInfo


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


SUPPORTED_ACCOUNT_FAMILIES = list(BINANCE_ACCOUNT_FAMILIES)
SUPPORTED_ASSET_CLASSES = [
    SPOT_ASSET_CLASS,
    OPTION_ASSET_CLASS,
    USDM_FUTURE_ASSET_CLASS,
    USDM_DELIVERY_FUTURE_ASSET_CLASS,
    COINM_FUTURE_ASSET_CLASS,
]
