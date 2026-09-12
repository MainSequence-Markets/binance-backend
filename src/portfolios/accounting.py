"""Binance USD-M position-aware accounting models."""

from __future__ import annotations

import datetime as dt
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

import numpy as np
import pandas as pd
from msm_portfolios.accounting import (
    AccountingStateView,
    EventBatch,
    EventCandidateBatch,
    LifecycleBatchContext,
    LifecycleEventModel,
    LifecycleInputBatch,
    LifecycleInputContract,
    LifecycleStateContract,
    MarketPriceValuationModel,
    PositionValuationModel,
    ValuationResult,
)
from msm_portfolios.rebalance_strategy import InstrumentExecutionSpec
from pydantic import Field

from mainsequence.meta_tables import TimeIndexTableRef, TimeIndexTableUpdater

from .exposure import BinancePortfolioExposureMapping

MarkDependency = TimeIndexTableUpdater | TimeIndexTableRef


def build_usdm_instrument_execution_specs(
    mappings: Sequence[BinancePortfolioExposureMapping],
) -> tuple[InstrumentExecutionSpec, ...]:
    """Build explicit executable terms exclusively from persisted sidecar mappings."""

    return tuple(
        InstrumentExecutionSpec(
            asset_identifier=mapping.held_asset_identifier,
            quantity_unit=mapping.contract_unit,
            target_measure="notional_weight",
            contract_multiplier=mapping.contract_size,
            quantity_step=mapping.quantity_step,
            price_asset_identifier=mapping.settlement_asset_identifier,
            settlement_style="variation_margin",
            terms_version=mapping.execution_terms_revision,
        )
        for mapping in sorted(mappings, key=lambda value: value.held_asset_identifier)
    )


class BinanceUsdmVariationMarginValuationModel(PositionValuationModel):
    """Value settled cash and obligations; linear perpetual fair value is zero."""

    model_identifier: ClassVar[str] = "binance.usdm_variation_margin_valuation"
    model_version: ClassVar[str] = "1"

    valuation_source: MarkDependency | None = Field(default=None, exclude=True)
    maximum_staleness: dt.timedelta = Field(default=dt.timedelta(days=1), gt=dt.timedelta(0))

    def declared_dependencies(self) -> dict[str, MarkDependency]:
        return {} if self.valuation_source is None else {"valuations": self.valuation_source}

    def required_input_contracts(self) -> dict[str, LifecycleInputContract]:
        return {
            "valuations": LifecycleInputContract(
                index_names=("time_index", "asset_identifier"),
                required_columns=(
                    "observed_at",
                    "price",
                    "price_asset_identifier",
                    "source_revision",
                ),
            )
        }

    def value(
        self,
        *,
        state: AccountingStateView,
        time_index: pd.Timestamp,
        valuation_asset_identifier: str,
        valuation_observations: pd.DataFrame,
        fx_observations: pd.DataFrame,
    ) -> ValuationResult:
        cash_only = AccountingStateView(
            positions=state.positions.iloc[0:0].copy(),
            cash=state.cash,
            obligations=state.obligations,
            lifecycle_state=state.lifecycle_state,
            execution_progress=state.execution_progress,
            state_identifier=state.state_identifier,
        )
        return MarketPriceValuationModel(
            price_column="price",
            maximum_staleness=self.maximum_staleness,
        ).value(
            state=cash_only,
            time_index=time_index,
            valuation_asset_identifier=valuation_asset_identifier,
            valuation_observations=valuation_observations,
            fx_observations=fx_observations,
        )


class BinanceUsdmVariationMarginCashFlowModel(LifecycleEventModel):
    """Settle linear perpetual mark-to-market before same-time execution."""

    model_identifier: ClassVar[str] = "binance.usdm_variation_margin"
    model_version: ClassVar[str] = "1"
    configuration_schema_version: ClassVar[int] = 1
    economic_ordering_priority: ClassVar[int] = -10

    mark_source: MarkDependency | None = Field(default=None, exclude=True)
    dependency_name: str = "marks"
    terms_by_asset_identifier: Mapping[str, Any]
    valuation_asset_identifier: str = Field(min_length=1)

    def declared_dependencies(self) -> dict[str, MarkDependency]:
        return {} if self.mark_source is None else {self.dependency_name: self.mark_source}

    def required_input_contracts(self) -> dict[str, LifecycleInputContract]:
        return {
            self.dependency_name: LifecycleInputContract(
                index_names=("time_index", "asset_identifier"),
                required_columns=(
                    "observed_at",
                    "price",
                    "price_asset_identifier",
                    "source_revision",
                ),
            )
        }

    def lifecycle_state_contract(self) -> LifecycleStateContract:
        return LifecycleStateContract(namespace="binance.usdm_variation_margin", schema_version=1)

    @staticmethod
    def state_identifier(asset_identifier: str) -> str:
        return f"binance.usdm_variation_margin:{asset_identifier}"

    def select_event_candidates(self, inputs: LifecycleInputBatch) -> EventCandidateBatch:
        frame = inputs.frames.get(self.dependency_name)
        if frame is None or frame.empty:
            return EventCandidateBatch.empty()
        flat = frame.copy().reset_index()
        required = {
            "time_index",
            "asset_identifier",
            "observed_at",
            "price",
            "price_asset_identifier",
            "source_revision",
        }
        missing = sorted(required - set(flat.columns))
        if missing:
            raise ValueError("Variation-margin marks are missing columns: " + ", ".join(missing))
        flat["time_index"] = pd.to_datetime(flat["time_index"], utc=True).astype(
            "datetime64[ns, UTC]"
        )
        flat["observed_at"] = pd.to_datetime(flat["observed_at"], utc=True).astype(
            "datetime64[ns, UTC]"
        )
        flat["asset_identifier"] = flat["asset_identifier"].astype(str)
        flat["price"] = pd.to_numeric(flat["price"], errors="raise").astype("float64")
        if not np.isfinite(flat["price"].to_numpy()).all() or (flat["price"] <= 0).any():
            raise ValueError("Variation-margin marks must be finite and strictly positive.")
        unsupported = sorted(set(flat["asset_identifier"]) - set(self.terms_by_asset_identifier))
        if unsupported:
            raise ValueError(
                "Variation-margin marks contain Assets without terms: " + ", ".join(unsupported)
            )
        if flat.duplicated(["time_index", "asset_identifier"]).any():
            raise ValueError("Variation-margin marks contain duplicate coordinates.")
        terms = flat["asset_identifier"].map(self.terms_by_asset_identifier)
        wrong_quotes = flat[
            flat["price_asset_identifier"].astype(str)
            != terms.map(lambda value: value.settlement_asset_identifier)
        ]
        if not wrong_quotes.empty:
            raise ValueError(
                "Variation-margin mark quote disagrees with instrument terms for: "
                + ", ".join(sorted(wrong_quotes["asset_identifier"].astype(str).unique()))
            )
        if (
            terms.map(lambda value: value.settlement_asset_identifier)
            != self.valuation_asset_identifier
        ).any():
            raise ValueError("Variation-margin terms must settle in the portfolio valuation Asset.")
        candidates = pd.DataFrame(
            {
                "event_local_identifier": [
                    f"{asset}:{timestamp.isoformat()}"
                    for asset, timestamp in zip(
                        flat["asset_identifier"], flat["time_index"], strict=True
                    )
                ],
                "time_index": flat["time_index"],
                "observed_at": flat["observed_at"],
                "source_identifier": [
                    f"BINANCE_USDM_MARK:{asset}:{timestamp.isoformat()}"
                    for asset, timestamp in zip(
                        flat["asset_identifier"], flat["time_index"], strict=True
                    )
                ],
                "source_revision": flat["source_revision"].astype(str),
                "event_type": "variation_margin",
                "phase": "pre_execution",
                "asset_identifier": flat["asset_identifier"],
                "price": flat["price"],
                "price_asset_identifier": flat["price_asset_identifier"].astype(str),
                "contract_size": terms.map(lambda value: value.contract_size),
                "quantity_unit": terms.map(lambda value: value.quantity_unit),
                "terms_version": terms.map(lambda value: value.terms_version),
            }
        )
        return EventCandidateBatch(
            candidates.sort_values(["time_index", "asset_identifier"], kind="stable")
        )

    def vectorization_keys(self, candidates: EventCandidateBatch) -> tuple[str, ...]:
        del candidates
        return ("asset_identifier",)

    def build_event_batch(self, context: LifecycleBatchContext) -> EventBatch:
        candidates = context.candidates.sort_values(
            ["time_index", "asset_identifier"], kind="stable"
        ).reset_index(drop=True)
        prior_marks = self._prior_marks(context.state)
        quantities = self._position_quantities(context.state)
        rows: list[dict[str, Any]] = []
        for candidate in candidates.to_dict(orient="records"):
            asset = str(candidate["asset_identifier"])
            current_price = float(candidate["price"])
            prior = prior_marks.get(asset)
            quantity = quantities.get(asset, 0.0)
            if prior is None and not math.isclose(quantity, 0.0, abs_tol=1e-15):
                raise ValueError(f"Held Future {asset!r} has no prior variation-margin mark.")
            amount = (
                0.0
                if prior is None
                else quantity * float(candidate["contract_size"]) * (current_price - prior)
            )
            common = {
                "event_local_identifier": candidate["event_local_identifier"],
                "time_index": candidate["time_index"],
                "observed_at": candidate["observed_at"],
                "source_identifier": candidate["source_identifier"],
                "source_revision": candidate["source_revision"],
                "event_type": candidate["event_type"],
                "phase": candidate["phase"],
                "terms_version": candidate["terms_version"],
            }
            if not math.isclose(amount, 0.0, abs_tol=1e-15):
                rows.append(
                    {
                        **common,
                        "record_kind": "cash_delta",
                        "asset_identifier": self.valuation_asset_identifier,
                        "balance_role": "settled_cash",
                        "quantity_delta": amount,
                        "quantity_unit": self.valuation_asset_identifier,
                        "amount_delta": amount,
                        "amount_asset_identifier": self.valuation_asset_identifier,
                        "recognized_pnl": amount,
                        "price": current_price,
                        "price_asset_identifier": candidate["price_asset_identifier"],
                    }
                )
            state_payload = {
                "schema_version": 1,
                "asset_identifier": asset,
                "mark_price": current_price,
                "mark_time_index": pd.Timestamp(candidate["time_index"]).isoformat(),
                "mark_source_revision": str(candidate["source_revision"]),
                "terms_version": str(candidate["terms_version"]),
            }
            rows.append(
                {
                    **common,
                    "record_kind": "lifecycle_state",
                    "state_identifier": self.state_identifier(asset),
                    "state_schema_version": 1,
                    "asset_identifier": asset,
                    "extension_payload": json.dumps(
                        state_payload, sort_keys=True, separators=(",", ":")
                    ),
                    "recognized_pnl": 0.0,
                }
            )
        return EventBatch.from_frame(pd.DataFrame(rows))

    def _prior_marks(self, state: AccountingStateView) -> dict[str, float]:
        if state.lifecycle_state is None or state.lifecycle_state.empty:
            return {}
        result: dict[str, float] = {}
        prefix = "binance.usdm_variation_margin:"
        for row in state.lifecycle_state.copy().reset_index().to_dict(orient="records"):
            identifier = str(row.get("state_identifier") or "")
            if not identifier.startswith(prefix):
                continue
            payload = json.loads(str(row["extension_payload"]))
            asset = identifier.removeprefix(prefix)
            terms = self.terms_by_asset_identifier.get(asset)
            if terms is None:
                continue
            if str(payload.get("terms_version")) != str(terms.terms_version):
                raise ValueError(
                    f"Variation-margin state terms changed for {asset!r}; tail replay is required."
                )
            result[asset] = float(payload["mark_price"])
        return result

    def _position_quantities(self, state: AccountingStateView) -> dict[str, float]:
        if state.positions is None or state.positions.empty:
            return {}
        result: dict[str, float] = {}
        for asset, selected in (
            state.positions.copy().reset_index().groupby("asset_identifier", sort=False)
        ):
            identifier = str(asset)
            terms = self.terms_by_asset_identifier.get(identifier)
            if terms is None:
                raise ValueError(f"Held Future {identifier!r} has no execution terms.")
            wrong_units = sorted(
                set(selected["quantity_unit"].astype(str)) - {str(terms.quantity_unit)}
            )
            if wrong_units:
                raise ValueError(
                    f"Position {identifier!r} uses incompatible quantity units: "
                    + ", ".join(wrong_units)
                )
            quantity = float(pd.to_numeric(selected["quantity"], errors="raise").sum())
            if not math.isfinite(quantity):
                raise ValueError(f"Position quantity for {identifier!r} must be finite.")
            result[identifier] = quantity
        return result


__all__ = [
    "BinanceUsdmVariationMarginCashFlowModel",
    "BinanceUsdmVariationMarginValuationModel",
    "build_usdm_instrument_execution_specs",
]
