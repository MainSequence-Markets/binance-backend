"""USD-M perpetual funding adapter for ms-markets position accounting."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

import numpy as np
import pandas as pd
from msm_portfolios.accounting import (
    CashDeltaBatch,
    EventBatch,
    EventCandidateBatch,
    LifecycleBatchContext,
    LifecycleInputBatch,
    LifecycleInputContract,
    PositionCashFlowModel,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mainsequence.meta_tables import TimeIndexTableRef, TimeIndexTableUpdater
from src.settings import BINANCE_FUTURES_TYPE, PERPETUAL_CONTRACT_TYPE

from .storage import BinancePerpetualFundingRateStorage


class BinanceUsdmPerpetualFundingTerms(BaseModel):
    """Immutable linear-contract terms consumed by the pure funding kernel."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    settlement_asset_identifier: str = Field(min_length=1)
    contract_size: float = Field(gt=0, allow_inf_nan=False)
    quantity_unit: str = Field(min_length=1)
    quantity_step: float = Field(gt=0, allow_inf_nan=False)
    terms_version: str = Field(min_length=1)

    @field_validator("terms_version")
    @classmethod
    def require_canonical_terms_revision(cls, value: str) -> str:
        revision = str(value)
        if len(revision) != 64 or any(
            character not in "0123456789abcdef" for character in revision
        ):
            raise ValueError("terms_version must be a lowercase SHA-256 digest.")
        return revision


class BinanceUsdmPerpetualFundingCashFlowModel(PositionCashFlowModel):
    """Post settled USD-M funding against the pre-execution signed position."""

    model_identifier: ClassVar[str] = "binance.usdm_perpetual_funding"
    model_version: ClassVar[str] = "1"
    configuration_schema_version: ClassVar[int] = 1
    economic_ordering_priority: ClassVar[int] = 0

    funding_source: TimeIndexTableUpdater | TimeIndexTableRef | None = Field(
        default=None,
        exclude=True,
        description="Canonical Binance funding observation dependency.",
    )
    dependency_name: str = "funding_rates"
    valuation_asset_identifier: str = Field(min_length=1)
    terms_by_asset_identifier: dict[str, BinanceUsdmPerpetualFundingTerms]

    @field_validator("terms_by_asset_identifier", mode="before")
    @classmethod
    def normalize_terms(cls, value: Any) -> dict[str, Any]:
        if not isinstance(value, Mapping) or not value:
            raise ValueError("USD-M funding requires contract terms for at least one Future.")
        return {str(key): item for key, item in value.items()}

    @model_validator(mode="after")
    def require_same_asset_settlement(self) -> "BinanceUsdmPerpetualFundingCashFlowModel":
        mismatched = sorted(
            identifier
            for identifier, terms in self.terms_by_asset_identifier.items()
            if terms.settlement_asset_identifier != self.valuation_asset_identifier
        )
        if mismatched:
            raise ValueError(
                "Version one requires USD-M funding settlement in the portfolio valuation "
                "Asset; mismatched Futures: " + ", ".join(mismatched)
            )
        return self

    def declared_dependencies(
        self,
    ) -> dict[str, TimeIndexTableUpdater | TimeIndexTableRef]:
        if self.funding_source is None:
            return {}
        return {self.dependency_name: self.funding_source}

    def required_input_contracts(self) -> dict[str, LifecycleInputContract]:
        return {
            self.dependency_name: LifecycleInputContract(
                index_names=(
                    "time_index",
                    "asset_identifier",
                    "source_event_identifier",
                    "source_revision",
                ),
                required_columns=(
                    "observed_at",
                    "funding_rate",
                    "mark_price",
                    "rate_type",
                ),
            )
        }

    def select_event_candidates(self, inputs: LifecycleInputBatch) -> EventCandidateBatch:
        funding = inputs.frames.get(self.dependency_name)
        if funding is None or funding.empty:
            return EventCandidateBatch.empty()
        flat = funding.copy().reset_index()
        required = {
            *self.required_input_contracts()[self.dependency_name].index_names,
            *self.required_input_contracts()[self.dependency_name].required_columns,
        }
        missing = sorted(required - set(flat.columns))
        if missing:
            raise ValueError("Funding observations are missing: " + ", ".join(missing))
        flat["time_index"] = pd.to_datetime(flat["time_index"], utc=True).astype(
            "datetime64[ns, UTC]"
        )
        flat["observed_at"] = pd.to_datetime(flat["observed_at"], utc=True).astype(
            "datetime64[ns, UTC]"
        )
        for column in ("funding_rate", "mark_price"):
            flat[column] = pd.to_numeric(flat[column], errors="raise").astype("float64")
            if not np.isfinite(flat[column]).all():
                raise ValueError(f"Funding observations require finite {column} values.")
        if (flat["mark_price"] <= 0).any():
            raise ValueError("Funding observations require strictly positive mark prices.")
        flat["asset_identifier"] = flat["asset_identifier"].astype(str)
        unsupported = sorted(set(flat["asset_identifier"]) - set(self.terms_by_asset_identifier))
        if unsupported:
            raise ValueError(
                "Funding observations contain Futures without configured terms: "
                + ", ".join(unsupported)
            )
        if flat.duplicated(
            subset=[
                "time_index",
                "asset_identifier",
                "source_event_identifier",
                "source_revision",
            ]
        ).any():
            raise ValueError("Funding observations contain duplicate economic coordinates.")
        event_identity = ["asset_identifier", "source_event_identifier"]
        revision_counts = flat.groupby(event_identity, sort=False).size()
        if (revision_counts > 1).any():
            raise ValueError(
                "Multiple revisions of one Binance funding event require upstream "
                "correction-tail replay support."
            )

        terms = flat["asset_identifier"].map(self.terms_by_asset_identifier)
        candidates = pd.DataFrame(
            {
                "event_local_identifier": flat["source_event_identifier"].astype(str),
                "time_index": flat["time_index"],
                "observed_at": flat["observed_at"],
                "source_identifier": flat["source_event_identifier"].astype(str),
                "source_revision": flat["source_revision"].astype(str),
                "event_type": "perpetual_funding",
                "phase": "pre_execution",
                "asset_identifier": flat["asset_identifier"],
                "funding_rate": flat["funding_rate"],
                "mark_price": flat["mark_price"],
                "rate_type": flat["rate_type"].astype(str),
                "settlement_asset_identifier": terms.map(
                    lambda value: value.settlement_asset_identifier
                ),
                "contract_size": terms.map(lambda value: value.contract_size),
                "quantity_unit": terms.map(lambda value: value.quantity_unit),
                "terms_version": terms.map(lambda value: value.terms_version),
            }
        )
        return EventCandidateBatch(
            candidates.sort_values(
                ["time_index", "asset_identifier", "event_local_identifier"],
                kind="stable",
            )
        )

    def vectorization_keys(self, candidates: EventCandidateBatch) -> tuple[str, ...]:
        del candidates
        return (
            "asset_identifier",
            "settlement_asset_identifier",
            "contract_size",
            "quantity_unit",
            "terms_version",
        )

    def build_event_batch(self, context: LifecycleBatchContext) -> EventBatch:
        batch = super().build_event_batch(context)
        frame = batch.to_frame()
        if frame.empty:
            frame["terms_version"] = pd.Series(dtype="object")
            return EventBatch.from_frame(frame)
        candidates = context.candidates.set_index(
            "event_local_identifier",
            drop=False,
        )
        frame["terms_version"] = frame["event_local_identifier"].map(candidates["terms_version"])
        return EventBatch.from_frame(frame)

    def calculate_cash_deltas(self, context: LifecycleBatchContext) -> CashDeltaBatch:
        candidates = context.candidates.reset_index(drop=True)
        if candidates.empty:
            return _empty_cash_delta_batch()

        positions = context.state.positions.copy().reset_index(drop=True)
        position_quantity_by_asset: dict[str, float] = {}
        if not positions.empty:
            positions["asset_identifier"] = positions["asset_identifier"].astype(str)
            for asset_identifier, asset_positions in positions.groupby(
                "asset_identifier", sort=False
            ):
                terms = self.terms_by_asset_identifier.get(asset_identifier)
                if terms is None:
                    continue
                wrong_units = sorted(
                    set(asset_positions["quantity_unit"].astype(str)) - {terms.quantity_unit}
                )
                if wrong_units:
                    raise ValueError(
                        f"Position {asset_identifier!r} uses quantity units {wrong_units!r}; "
                        f"expected {terms.quantity_unit!r}."
                    )
                quantity = float(pd.to_numeric(asset_positions["quantity"], errors="raise").sum())
                if not math.isfinite(quantity):
                    raise ValueError(f"Position quantity for {asset_identifier!r} must be finite.")
                position_quantity_by_asset[asset_identifier] = quantity

        signed_quantities = (
            candidates["asset_identifier"].map(position_quantity_by_asset).fillna(0.0)
        )
        held = signed_quantities.ne(0.0)
        selected = candidates.loc[held].reset_index(drop=True)
        quantities = signed_quantities.loc[held].to_numpy(dtype="float64")
        if selected.empty:
            return _empty_cash_delta_batch()
        amounts = (
            -quantities
            * selected["contract_size"].to_numpy(dtype="float64")
            * selected["mark_price"].to_numpy(dtype="float64")
            * selected["funding_rate"].to_numpy(dtype="float64")
        )
        if not np.isfinite(amounts).all():
            raise ValueError("Calculated USD-M funding amounts must be finite.")
        return CashDeltaBatch(
            event_local_identifier=selected["event_local_identifier"].to_numpy(),
            amount_delta=amounts,
            amount_asset_identifier=selected["settlement_asset_identifier"].to_numpy(),
            balance_role=np.repeat("settled_cash", len(selected)),
            recognized_pnl=amounts,
        )


def _empty_cash_delta_batch() -> CashDeltaBatch:
    return CashDeltaBatch(
        event_local_identifier=np.asarray([], dtype=object),
        amount_delta=np.asarray([], dtype="float64"),
        amount_asset_identifier=np.asarray([], dtype=object),
        balance_role=np.asarray([], dtype=object),
        recognized_pnl=np.asarray([], dtype="float64"),
    )


def resolve_usdm_perpetual_funding_terms(
    asset_identifiers: Sequence[str],
    *,
    valuation_asset_identifier: str,
) -> dict[str, BinanceUsdmPerpetualFundingTerms]:
    """Resolve immutable model terms from registered Binance Future sidecars."""

    from src.assets.binance_asset_characteristics import (
        BINANCE_USDM_FUTURES_ASSET_FAMILY,
        load_binance_asset_characteristics_lookup,
    )

    identifiers = list(dict.fromkeys(str(value) for value in asset_identifiers))
    lookup = load_binance_asset_characteristics_lookup(
        asset_unique_identifiers=identifiers
    ).by_asset_unique_identifier
    terms_by_asset: dict[str, BinanceUsdmPerpetualFundingTerms] = {}
    blockers: list[str] = []
    for identifier in identifiers:
        row = lookup.get(identifier)
        if row is None:
            blockers.append(f"missing Binance characteristics for {identifier}")
            continue
        settlement = str(row.margin_asset_unique_identifier or "")
        contract_size = float(row.contract_size or "nan")
        base_identifier = str(row.base_asset_unique_identifier or "")
        quantity_unit = base_identifier.split("__", 1)[0]
        quantity_step = float(row.quantity_step or "nan")
        terms_version = str(row.execution_terms_revision or "")
        if (
            row.asset_family != BINANCE_USDM_FUTURES_ASSET_FAMILY
            or row.asset_kind != "usdm_future"
            or row.futures_type != BINANCE_FUTURES_TYPE
            or row.contract_type != PERPETUAL_CONTRACT_TYPE
            or row.quote_asset_unique_identifier != settlement
            or settlement != valuation_asset_identifier
            or not math.isfinite(contract_size)
            or contract_size <= 0
            or not quantity_unit
            or not math.isfinite(quantity_step)
            or quantity_step <= 0
            or len(terms_version) != 64
        ):
            blockers.append(f"incompatible USD-M perpetual terms for {identifier}")
            continue
        terms_by_asset[identifier] = BinanceUsdmPerpetualFundingTerms(
            settlement_asset_identifier=settlement,
            contract_size=contract_size,
            quantity_unit=quantity_unit,
            quantity_step=quantity_step,
            terms_version=terms_version,
        )
    if blockers:
        raise ValueError("Funding terms are blocked: " + "; ".join(blockers))
    return terms_by_asset


def canonical_funding_rate_source() -> TimeIndexTableRef:
    """Resolve the project's one funding table without user-supplied UIDs."""

    return TimeIndexTableRef.from_uid(
        str(BinancePerpetualFundingRateStorage.get_time_index_meta_table().uid)
    )


def build_binance_usdm_funding_cash_flow_model(
    asset_identifiers: Sequence[str],
    *,
    valuation_asset_identifier: str,
    funding_source: TimeIndexTableUpdater | TimeIndexTableRef | None = None,
) -> BinanceUsdmPerpetualFundingCashFlowModel:
    return BinanceUsdmPerpetualFundingCashFlowModel(
        funding_source=(
            funding_source if funding_source is not None else canonical_funding_rate_source()
        ),
        valuation_asset_identifier=valuation_asset_identifier,
        terms_by_asset_identifier=resolve_usdm_perpetual_funding_terms(
            asset_identifiers,
            valuation_asset_identifier=valuation_asset_identifier,
        ),
    )


__all__ = [
    "BinanceUsdmPerpetualFundingCashFlowModel",
    "BinanceUsdmPerpetualFundingTerms",
    "build_binance_usdm_funding_cash_flow_model",
    "canonical_funding_rate_source",
    "resolve_usdm_perpetual_funding_terms",
]
