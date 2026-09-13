"""Resolve currency signal members to registered Binance portfolio exposures."""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from msm.api.derivatives import FutureKind, FutureSettlementModel

from src.assets.binance_asset_characteristics import (
    BINANCE_USDM_FUTURES_ASSET_FAMILY,
    BinanceAssetCharacteristics,
    BinanceAssetCharacteristicsTable,
    ensure_binance_asset_characteristics_context,
)
from src.assets.binance_futures_msm import query_future_details_by_asset_uid
from src.assets.msm_asset_registry import query_msm_assets_by_unique_identifier
from src.settings import BINANCE_FUTURES_TYPE, PERPETUAL_CONTRACT_TYPE


@dataclass(frozen=True, slots=True)
class BinancePortfolioExposureMapping:
    """One verified source-currency to held-Future mapping."""

    source_currency_identifier: str
    held_asset_identifier: str
    binance_symbol: str
    contract_size: float
    quantity_step: float
    contract_unit: str
    settlement_asset_identifier: str
    execution_terms_revision: str

    def summary(self) -> dict[str, Any]:
        return {
            "source_currency_identifier": self.source_currency_identifier,
            "held_asset_identifier": self.held_asset_identifier,
            "binance_symbol": self.binance_symbol,
            "contract_size": self.contract_size,
            "quantity_step": self.quantity_step,
            "contract_unit": self.contract_unit,
            "settlement_asset_identifier": self.settlement_asset_identifier,
            "execution_terms_revision": self.execution_terms_revision,
        }


@dataclass(frozen=True, slots=True)
class BinanceExposureMappingEvaluation:
    """Valid mappings plus per-currency rejection evidence for Universe derivation."""

    mappings: tuple[BinancePortfolioExposureMapping, ...]
    blockers_by_source: Mapping[str, str]


def _uuid(value: Any) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value)).strip().upper()


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    try:
        return _uuid(value)
    except (TypeError, ValueError, AttributeError):
        return None


def _decimal(value: Any) -> Decimal | None:
    try:
        normalized = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return normalized if normalized.is_finite() else None


def evaluate_usdm_perpetual_exposure_mappings(
    source_currency_identifiers: Sequence[str],
    *,
    valuation_quote_asset: Any,
    characteristics_rows: Sequence[BinanceAssetCharacteristics],
    registered_assets: Mapping[str, Any],
    future_details_by_asset_uid: Mapping[uuid.UUID, Mapping[str, Any]],
) -> BinanceExposureMappingEvaluation:
    """Evaluate every source currency without failing the complete candidate scan."""

    sources = tuple(sorted({str(value) for value in source_currency_identifiers}))
    if not sources:
        raise ValueError("USD-M exposure mapping requires at least one source currency.")
    quote_identifier = str(getattr(valuation_quote_asset, "unique_identifier", ""))
    quote_uid = getattr(valuation_quote_asset, "uid", None)
    if not quote_identifier or quote_uid is None:
        raise ValueError("Valuation quote Asset must expose uid and unique_identifier.")
    quote_symbol = quote_identifier.split("__", 1)[0].upper()

    rows_by_base: dict[str, list[BinanceAssetCharacteristics]] = defaultdict(list)
    for row in characteristics_rows:
        base = str(row.base_asset_unique_identifier or "")
        if base in sources:
            rows_by_base[base].append(row)

    mappings: list[BinancePortfolioExposureMapping] = []
    blockers_by_source: dict[str, str] = {}
    for source in sources:
        if source == quote_identifier:
            blockers_by_source[source] = (
                f"{source} is the valuation quote Asset and has no USD-M perpetual exposure"
            )
            continue
        candidates: list[BinancePortfolioExposureMapping] = []
        rejected: list[str] = []
        base_symbol = source.split("__", 1)[0].upper()
        for row in rows_by_base.get(source, []):
            identifier = str(row.asset_unique_identifier)
            asset = registered_assets.get(identifier)
            detail = (
                future_details_by_asset_uid.get(_uuid(asset.uid))
                if asset is not None and getattr(asset, "uid", None) is not None
                else None
            )
            sidecar_size = _decimal(row.contract_size)
            quantity_step = _decimal(row.quantity_step)
            terms_revision = str(row.execution_terms_revision or "")
            detail_size = _decimal(detail.get("contract_size")) if detail is not None else None
            reasons: list[str] = []
            if row.asset_family != BINANCE_USDM_FUTURES_ASSET_FAMILY:
                reasons.append("not USD-M")
            if row.asset_kind != "usdm_future":
                reasons.append("not a USD-M Future")
            if row.futures_type != BINANCE_FUTURES_TYPE:
                reasons.append("wrong futures family")
            if row.contract_type != PERPETUAL_CONTRACT_TYPE:
                reasons.append("not perpetual")
            if row.quote_asset_unique_identifier != quote_identifier:
                reasons.append("wrong quote Asset")
            if row.margin_asset_unique_identifier != quote_identifier:
                reasons.append("wrong margin Asset")
            if str(row.status or "").upper() != "TRADING":
                reasons.append("not trading")
            if not row.binance_symbol:
                reasons.append("missing Binance symbol")
            if asset is None or str(getattr(asset, "asset_type", "")) != "future":
                reasons.append("missing canonical Future Asset")
            if detail is None:
                reasons.append("missing Future details")
            else:
                if _enum_value(detail.get("kind")) != FutureKind.PERPETUAL.value:
                    reasons.append("generic Future is not perpetual")
                if (
                    _enum_value(detail.get("settlement_model"))
                    != FutureSettlementModel.LINEAR.value
                ):
                    reasons.append("generic Future is not linear")
                if _uuid_or_none(detail.get("settlement_asset")) != _uuid(quote_uid):
                    reasons.append("wrong settlement Asset")
                if _uuid_or_none(detail.get("margin_asset")) != _uuid(quote_uid):
                    reasons.append("wrong generic margin Asset")
                if detail.get("expires_at") is not None:
                    reasons.append("perpetual Future has expiry")
                if str(detail.get("quote_unit") or "").upper() != quote_symbol:
                    reasons.append("wrong quote unit")
                if str(detail.get("contract_unit") or "").upper() != base_symbol:
                    reasons.append("wrong contract unit")
            if quantity_step is None or quantity_step <= 0:
                reasons.append("missing or invalid quantity step")
            if len(terms_revision) != 64 or any(
                character not in "0123456789abcdef" for character in terms_revision
            ):
                reasons.append("missing or invalid execution terms revision")
            if (
                sidecar_size is None
                or sidecar_size <= 0
                or detail_size is None
                or detail_size <= 0
                or sidecar_size != detail_size
            ):
                reasons.append("invalid or inconsistent contract size")
            if reasons:
                rejected.append(f"{identifier} ({', '.join(reasons)})")
                continue
            contract_size = float(detail_size)
            if not math.isfinite(contract_size) or contract_size <= 0:
                rejected.append(f"{identifier} (invalid contract size)")
                continue
            candidates.append(
                BinancePortfolioExposureMapping(
                    source_currency_identifier=source,
                    held_asset_identifier=identifier,
                    binance_symbol=str(row.binance_symbol).upper(),
                    contract_size=contract_size,
                    quantity_step=float(quantity_step),
                    contract_unit=str(detail["contract_unit"]).upper(),
                    settlement_asset_identifier=quote_identifier,
                    execution_terms_revision=terms_revision,
                )
            )
        if len(candidates) != 1:
            if not candidates:
                detail = "; rejected " + ", ".join(rejected) if rejected else ""
                blockers_by_source[source] = (
                    f"missing active compatible USD-M perpetual for {source}{detail}"
                )
            else:
                blockers_by_source[source] = (
                    f"ambiguous USD-M perpetuals for {source}: "
                    + ", ".join(sorted(value.held_asset_identifier for value in candidates))
                )
            continue
        mappings.append(candidates[0])

    held_identifiers = [mapping.held_asset_identifier for mapping in mappings]
    if len(set(held_identifiers)) != len(held_identifiers):
        duplicate_targets = {
            identifier for identifier in held_identifiers if held_identifiers.count(identifier) > 1
        }
        for source in sources:
            if any(
                mapping.source_currency_identifier == source
                and mapping.held_asset_identifier in duplicate_targets
                for mapping in mappings
            ):
                blockers_by_source[source] = (
                    "multiple source currencies resolve to the same Future Asset"
                )
        mappings = [
            mapping
            for mapping in mappings
            if mapping.source_currency_identifier not in blockers_by_source
        ]
    return BinanceExposureMappingEvaluation(
        mappings=tuple(sorted(mappings, key=lambda value: value.source_currency_identifier)),
        blockers_by_source=dict(sorted(blockers_by_source.items())),
    )


def select_usdm_perpetual_exposure_mappings(
    source_currency_identifiers: Sequence[str],
    *,
    valuation_quote_asset: Any,
    characteristics_rows: Sequence[BinanceAssetCharacteristics],
    registered_assets: Mapping[str, Any],
    future_details_by_asset_uid: Mapping[uuid.UUID, Mapping[str, Any]],
) -> tuple[BinancePortfolioExposureMapping, ...]:
    """Require one unambiguous active linear USD-M Future per source currency."""

    evaluation = evaluate_usdm_perpetual_exposure_mappings(
        source_currency_identifiers,
        valuation_quote_asset=valuation_quote_asset,
        characteristics_rows=characteristics_rows,
        registered_assets=registered_assets,
        future_details_by_asset_uid=future_details_by_asset_uid,
    )
    if evaluation.blockers_by_source:
        raise ValueError(
            "USD-M portfolio exposure mapping is blocked: "
            + "; ".join(evaluation.blockers_by_source.values())
        )
    return evaluation.mappings


def _load_usdm_perpetual_exposure_evidence(
    sources: tuple[str, ...],
    *,
    valuation_quote_asset: Any,
) -> BinanceExposureMappingEvaluation:
    quote_identifier = str(getattr(valuation_quote_asset, "unique_identifier", ""))
    context = ensure_binance_asset_characteristics_context()
    from msm.api.base import operation_result_rows
    from msm.repositories.crud import search_model

    result = search_model(
        context,
        model=BinanceAssetCharacteristicsTable,
        filters={
            "asset_family": BINANCE_USDM_FUTURES_ASSET_FAMILY,
            "asset_kind": "usdm_future",
            "futures_type": BINANCE_FUTURES_TYPE,
            "contract_type": PERPETUAL_CONTRACT_TYPE,
            "quote_asset_unique_identifier": quote_identifier,
            "margin_asset_unique_identifier": quote_identifier,
        },
        in_filters={"base_asset_unique_identifier": list(sources)},
        limit=max(500, len(sources) * 20),
    )
    rows = [
        BinanceAssetCharacteristics.model_validate(row) for row in operation_result_rows(result)
    ]
    identifiers = sorted({row.asset_unique_identifier for row in rows})
    assets = query_msm_assets_by_unique_identifier(identifiers)
    details = query_future_details_by_asset_uid([asset.uid for asset in assets.values()])
    return evaluate_usdm_perpetual_exposure_mappings(
        sources,
        valuation_quote_asset=valuation_quote_asset,
        characteristics_rows=rows,
        registered_assets=assets,
        future_details_by_asset_uid=details,
    )


def resolve_eligible_usdm_perpetual_exposure_mappings(
    source_currency_identifiers: Sequence[str],
    *,
    valuation_quote_asset: Any,
) -> BinanceExposureMappingEvaluation:
    """Resolve eligible mappings and rejection evidence for a Derived Universe scan."""

    sources = tuple(sorted({str(value) for value in source_currency_identifiers}))
    if not sources:
        raise ValueError("USD-M exposure mapping requires at least one source currency.")
    return _load_usdm_perpetual_exposure_evidence(
        sources,
        valuation_quote_asset=valuation_quote_asset,
    )


def resolve_usdm_perpetual_exposure_mappings(
    source_currency_identifiers: Sequence[str],
    *,
    valuation_quote_asset: Any,
) -> tuple[BinancePortfolioExposureMapping, ...]:
    """Resolve mappings through the attached project and ms-markets tables."""

    sources = tuple(sorted({str(value) for value in source_currency_identifiers}))
    if not sources:
        raise ValueError("USD-M exposure mapping requires at least one source currency.")
    evaluation = _load_usdm_perpetual_exposure_evidence(
        sources,
        valuation_quote_asset=valuation_quote_asset,
    )
    if evaluation.blockers_by_source:
        raise ValueError(
            "USD-M portfolio exposure mapping is blocked: "
            + "; ".join(evaluation.blockers_by_source.values())
        )
    return evaluation.mappings


__all__ = [
    "BinancePortfolioExposureMapping",
    "BinanceExposureMappingEvaluation",
    "evaluate_usdm_perpetual_exposure_mappings",
    "resolve_eligible_usdm_perpetual_exposure_mappings",
    "resolve_usdm_perpetual_exposure_mappings",
    "select_usdm_perpetual_exposure_mappings",
]
