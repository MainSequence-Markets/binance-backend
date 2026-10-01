"""Lifecycle, planning, and materialization for first-class Derived Universes."""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from src.assets.binance_spot import build_currency_unique_identifier
from src.assets.binance_usdm_futures import (
    BinanceUsdmFuturesRegistrationPlan,
    build_usdm_futures_registration_plan_for_symbols,
    register_binance_usdm_futures_assets,
)
from src.assets.binance_usdm_futures_source import (
    BinanceUsdmPerpetualSymbol,
    fetch_binance_usdm_futures_exchange_info,
    load_binance_usdm_perpetual_symbols,
)
from src.universes.coinlore import CoinLoreMarketCapRecord, fetch_coinlore_market_caps
from src.universes.derived_registry import (
    DerivedUniverse,
    DerivedUniverseMapping,
    DerivedUniverseTargetType,
    create_derived_universe_row,
    get_derived_universe,
    list_derived_universe_mappings,
    list_derived_universes,
    replace_active_derived_universe_mappings,
    set_derived_universe_locked,
)
from src.universes.materialized import require_asset_universe_links
from src.universes.services import (
    MarketCapProvider,
    MarketCapUniversePlan,
    build_market_cap_universe_plan,
    register_missing_currencies,
)

DERIVED_UNIVERSE_PREFIX = "BINANCE__DERIVED_UNIVERSE__"


@dataclass(frozen=True, slots=True)
class DerivedUniversePlan:
    """One immutable currency-ranking projection into target instruments."""

    derived_universe_uid: str
    source_universe_uid: str
    asset_category_uid: str
    target_type: DerivedUniverseTargetType
    valuation_quote_asset_uid: str | None
    market_cap_plan: MarketCapUniversePlan
    futures_registration_plan: BinanceUsdmFuturesRegistrationPlan | None
    mappings: tuple[dict[str, Any], ...]
    mapping_rejections: tuple[dict[str, str], ...]
    blockers: tuple[str, ...]

    @property
    def observed_at(self) -> dt.datetime:
        return self.market_cap_plan.observed_at

    @property
    def target_asset_identifiers(self) -> tuple[str, ...]:
        return tuple(str(row["target_asset_identifier"]) for row in self.mappings)

    def summary(self) -> dict[str, Any]:
        return {
            "derived_universe_uid": self.derived_universe_uid,
            "source_universe_uid": self.source_universe_uid,
            "asset_category_uid": self.asset_category_uid,
            "target_type": self.target_type,
            "valuation_quote_asset_uid": self.valuation_quote_asset_uid,
            "observed_at": self.observed_at,
            "selected_count": len(self.mappings),
            "target_asset_identifiers": list(self.target_asset_identifiers),
            "mappings": [dict(row) for row in self.mappings],
            "mapping_rejections": [dict(row) for row in self.mapping_rejections],
            "futures_registration": (
                None
                if self.futures_registration_plan is None
                else self.futures_registration_plan.summary()
            ),
            "market_cap_plan": self.market_cap_plan.summary(),
            "blockers": list(self.blockers),
            "can_execute": not self.blockers,
        }


def category_identifier_for_derived_universe(value: uuid.UUID | str) -> str:
    return f"{DERIVED_UNIVERSE_PREFIX}{str(value).upper()}"


def _asset_by_uid(asset_uid: uuid.UUID | str) -> Any | None:
    from msm.api.assets import Asset

    return Asset.get_by_uid(asset_uid)


def _mapping_values(
    record: CoinLoreMarketCapRecord,
    target: Any | None,
) -> dict[str, Any]:
    source_identifier = build_currency_unique_identifier(record.symbol)
    if target is None:
        return {
            "source_asset_identifier": source_identifier,
            "target_asset_identifier": source_identifier,
            "provider_rank": record.rank,
            "binance_symbol": None,
            "contract_size": None,
            "quantity_step": None,
            "contract_unit": None,
            "settlement_asset_identifier": None,
            "execution_terms_revision": None,
        }
    return {
        "source_asset_identifier": source_identifier,
        "target_asset_identifier": target.unique_identifier,
        "provider_rank": record.rank,
        "binance_symbol": target.symbol,
        "contract_size": float(target.contract_size),
        "quantity_step": float(target.quantity_step),
        "contract_unit": target.base_asset_symbol,
        "settlement_asset_identifier": build_currency_unique_identifier(
            target.margin_asset_symbol
        ),
        "execution_terms_revision": target.execution_terms_revision,
    }


def _currency_symbol_from_asset(asset: Any) -> str:
    identifier = str(getattr(asset, "unique_identifier", "")).strip().upper()
    symbol, separator, venue = identifier.partition("__")
    if not symbol or separator != "__" or venue != "BINANCE" or "/" in symbol:
        raise ValueError(
            "Derived Universe valuation quote Asset must use a canonical Binance "
            "currency identifier such as USDT__BINANCE."
        )
    return symbol


def _eligible_usdm_perpetuals(
    records: Sequence[CoinLoreMarketCapRecord],
    *,
    quote_symbol: str,
    futures_exchange_info: Mapping[str, Any],
) -> tuple[list[BinanceUsdmPerpetualSymbol], list[dict[str, str]]]:
    """Intersect source members with currently trading, quote-compatible perpetuals."""

    candidates_by_base: dict[str, list[BinanceUsdmPerpetualSymbol]] = defaultdict(list)
    selected_symbols = {record.symbol.upper() for record in records}
    for symbol in load_binance_usdm_perpetual_symbols(dict(futures_exchange_info)):
        if symbol.base_asset.upper() not in selected_symbols:
            continue
        if symbol.status.upper() != "TRADING":
            continue
        if symbol.quote_asset.upper() != quote_symbol:
            continue
        if symbol.margin_asset.upper() != quote_symbol:
            continue
        candidates_by_base[symbol.base_asset.upper()].append(symbol)

    eligible: list[BinanceUsdmPerpetualSymbol] = []
    rejections: list[dict[str, str]] = []
    for record in records:
        source_identifier = build_currency_unique_identifier(record.symbol)
        candidates = candidates_by_base.get(record.symbol.upper(), [])
        if not candidates:
            rejections.append(
                {
                    "source_asset_identifier": source_identifier,
                    "reason": (
                        "no TRADING Binance USD-M PERPETUAL with quote and margin "
                        f"asset {quote_symbol}"
                    ),
                }
            )
            continue
        if len(candidates) > 1:
            rejections.append(
                {
                    "source_asset_identifier": source_identifier,
                    "reason": "multiple compatible Binance USD-M perpetuals: "
                    + ", ".join(sorted(value.symbol for value in candidates)),
                }
            )
            continue
        eligible.append(candidates[0])
    return eligible, rejections


def build_derived_universe_plan(
    derived: DerivedUniverse,
    *,
    provider: MarketCapProvider = fetch_coinlore_market_caps,
    provider_records: Sequence[CoinLoreMarketCapRecord] | None = None,
    rejected_records: Sequence[dict[str, Any]] | None = None,
    binance_currency_symbols: set[str] | None = None,
    futures_exchange_info: Mapping[str, Any] | None = None,
    spot_exchange_info: Mapping[str, Any] | None = None,
    existing_assets_by_identifier: Mapping[str, Any] | None = None,
    observed_at: dt.datetime | None = None,
) -> DerivedUniversePlan:
    """Project every source-Universe member that has a live eligible target."""

    source_universe, source, _ = require_asset_universe_links(
        derived.source_universe_uid
    )
    if source_universe.is_locked:
        raise ValueError(f"Source Asset Universe {source_universe.uid!s} is locked.")
    if derived.is_locked:
        raise ValueError(f"Derived Universe {derived.uid!s} is locked.")

    market_cap_plan = build_market_cap_universe_plan(
        source,
        universe_uid=source_universe.uid,
        asset_category_uid=source_universe.asset_category_uid,
        provider=provider,
        provider_records=provider_records,
        rejected_records=rejected_records,
        binance_currency_symbols=binance_currency_symbols,
        existing_assets_by_identifier=existing_assets_by_identifier,
        observed_at=observed_at,
    )
    mapping_rejections: list[dict[str, str]] = []
    futures_registration_plan = None
    targets_by_source_symbol: dict[str, Any] = {}
    if derived.target_type == "usdm_perpetual":
        quote_asset = _asset_by_uid(derived.valuation_quote_asset_uid)
        if quote_asset is None:
            raise LookupError(
                "Derived Universe valuation quote Asset does not exist: "
                f"{derived.valuation_quote_asset_uid!s}"
            )
        quote_symbol = _currency_symbol_from_asset(quote_asset)
        live_exchange_info = (
            dict(futures_exchange_info)
            if futures_exchange_info is not None
            else fetch_binance_usdm_futures_exchange_info()
        )
        eligible, mapping_rejections = _eligible_usdm_perpetuals(
            market_cap_plan.selected_records,
            quote_symbol=quote_symbol,
            futures_exchange_info=live_exchange_info,
        )
        if eligible:
            futures_registration_plan = build_usdm_futures_registration_plan_for_symbols(
                eligible,
                live_exchange_info,
                spot_exchange_info=(
                    None if spot_exchange_info is None else dict(spot_exchange_info)
                ),
            )
            targets_by_source_symbol = {
                target.base_asset_symbol: target
                for target in futures_registration_plan.perpetuals
            }

    mappings = tuple(
        _mapping_values(record, targets_by_source_symbol.get(record.symbol.upper()))
        for record in market_cap_plan.selected_records
        if derived.target_type == "base_currency"
        or record.symbol.upper() in targets_by_source_symbol
    )
    blockers = list(market_cap_plan.blockers)
    if derived.target_type == "usdm_perpetual" and not mappings:
        blockers.append(
            "No source-Universe currency has a currently TRADING compatible Binance "
            "USD-M perpetual."
        )
    return DerivedUniversePlan(
        derived_universe_uid=str(derived.uid),
        source_universe_uid=str(source_universe.uid),
        asset_category_uid=str(derived.asset_category_uid),
        target_type=derived.target_type,
        valuation_quote_asset_uid=(
            None
            if derived.valuation_quote_asset_uid is None
            else str(derived.valuation_quote_asset_uid)
        ),
        market_cap_plan=market_cap_plan,
        futures_registration_plan=futures_registration_plan,
        mappings=mappings,
        mapping_rejections=tuple(mapping_rejections),
        blockers=tuple(dict.fromkeys(blockers)),
    )


def plan_derived_universe(value: uuid.UUID | str) -> DerivedUniversePlan:
    derived = get_derived_universe(value)
    if derived is None:
        raise LookupError(f"Derived Universe {value!s} does not exist.")
    return build_derived_universe_plan(derived)


def execute_derived_universe_plan(plan: DerivedUniversePlan) -> dict[str, Any]:
    """Persist target membership and mappings, then publish the exact ranking batch."""

    from msm.api.assets import AssetCategory

    from src.assets.msm_asset_registry import query_msm_assets_by_unique_identifier
    from src.data_nodes.base_currency_market_cap import (
        BaseCurrencyMarketCapConfig,
        CoinLoreBaseCurrencyMarketCap,
    )

    if plan.blockers:
        raise ValueError("Derived Universe plan is blocked: " + " ".join(plan.blockers))
    executable_market_cap = register_missing_currencies(plan.market_cap_plan)
    if plan.futures_registration_plan is not None:
        register_binance_usdm_futures_assets(plan.futures_registration_plan)
    targets = query_msm_assets_by_unique_identifier(list(plan.target_asset_identifiers))
    missing = sorted(set(plan.target_asset_identifiers) - set(targets))
    if missing:
        raise ValueError("Derived target Assets are not registered: " + ", ".join(missing))
    memberships = AssetCategory.replace_memberships(
        category_uid=plan.asset_category_uid,
        asset_uids=[targets[identifier].uid for identifier in plan.target_asset_identifiers],
    )
    persisted = replace_active_derived_universe_mappings(
        plan.derived_universe_uid,
        plan.mappings,
        selected_at=plan.observed_at,
    )
    node = CoinLoreBaseCurrencyMarketCap(
        config=BaseCurrencyMarketCapConfig(
            universe_uid=uuid.UUID(plan.source_universe_uid)
        )
    )
    node.set_prepared_plan(executable_market_cap)
    error_on_last_update, frame = node.run()
    if error_on_last_update:
        raise RuntimeError(
            f"Market-cap publication failed for Derived Universe {plan.derived_universe_uid}."
        )
    return {
        **plan.summary(),
        "executed": True,
        "membership_count": len(memberships),
        "mapping_count": len(persisted),
        "published_row_count": 0 if frame is None else len(frame.index),
    }


def run_derived_universe(value: uuid.UUID | str, *, execute: bool = False) -> dict[str, Any]:
    plan = plan_derived_universe(value)
    if not execute:
        return {**plan.summary(), "executed": False}
    return execute_derived_universe_plan(plan)


def create_derived_universe(
    *,
    name: str,
    source_universe_uid: uuid.UUID | str,
    target_type: DerivedUniverseTargetType,
    valuation_quote_asset_uid: uuid.UUID | str | None = None,
) -> dict[str, Any]:
    from msm.api.assets import AssetCategory
    from msm.base import new_markets_uid

    normalized_name = str(name or "").strip()
    if not normalized_name:
        raise ValueError("Derived Universe name must not be empty.")
    source_universe, _source, _category = require_asset_universe_links(
        source_universe_uid
    )
    if source_universe.is_locked:
        raise ValueError(f"Source Asset Universe {source_universe.uid!s} is locked.")
    quote_uid = None
    if valuation_quote_asset_uid is not None:
        quote = _asset_by_uid(valuation_quote_asset_uid)
        if quote is None:
            raise LookupError(
                f"Valuation quote Asset {valuation_quote_asset_uid!s} does not exist."
            )
        if str(getattr(quote, "asset_type", "")) != "currency":
            raise ValueError("valuation_quote_asset_uid must reference a currency Asset.")
        quote_uid = quote.uid
    derived_uid = new_markets_uid()
    category = None
    row = None
    try:
        category = AssetCategory.create(
            unique_identifier=category_identifier_for_derived_universe(derived_uid),
            display_name=normalized_name,
            description=(
                f"Materialized {target_type} projection of Asset Universe "
                f"{source_universe.uid!s}."
            ),
            metadata_json=None,
        )
        row = create_derived_universe_row(
            uid=derived_uid,
            name=normalized_name,
            source_universe_uid=source_universe.uid,
            target_type=target_type,
            valuation_quote_asset_uid=quote_uid,
            asset_category_uid=category.uid,
        )
        return get_derived_universe_view(row.uid) or row.model_dump(mode="json")
    except Exception:
        if row is not None:
            DerivedUniverse.delete(row.uid)
        if category is not None:
            AssetCategory.delete(category.uid)
        raise


def _category_assets(category_uid: uuid.UUID | str) -> list[dict[str, Any]]:
    from msm.api.base import operation_result_rows
    from msm.bootstrap import resolve_runtime
    from msm.models import AssetCategoryMembershipTable, AssetTable
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    from src.assets.msm_runtime import create_universe_markets_runtime

    create_universe_markets_runtime()
    models = [AssetCategoryMembershipTable, AssetTable]
    runtime = resolve_runtime(models=models, row_model_name="AssetCategoryMembership")
    statement = (
        select(
            AssetTable.uid.label("uid"),
            AssetTable.unique_identifier.label("unique_identifier"),
            AssetTable.asset_type.label("asset_type"),
        )
        .join(
            AssetCategoryMembershipTable,
            AssetCategoryMembershipTable.asset_uid == AssetTable.uid,
        )
        .where(AssetCategoryMembershipTable.category_uid == uuid.UUID(str(category_uid)))
        .order_by(AssetTable.unique_identifier.asc())
    )
    operation = compile_markets_statement(
        statement,
        context=runtime.context,
        operation="select",
        models=models,
        access="read",
    )
    return [
        {**row, "uid": str(row["uid"])}
        for row in operation_result_rows(
            execute_markets_operation(operation, context=runtime.context)
        )
    ]


def get_derived_universe_view(value: uuid.UUID | str) -> dict[str, Any] | None:
    from msm.api.assets import AssetCategory

    row = get_derived_universe(value)
    if row is None:
        return None
    category = AssetCategory.get_by_uid(row.asset_category_uid)
    if category is None:
        raise RuntimeError(
            f"Derived Universe {row.uid!s} references a missing AssetCategory."
        )
    mappings = list_derived_universe_mappings(row.uid, active_only=True)
    return {
        **row.model_dump(mode="json"),
        "display_name": category.display_name,
        "asset_count": len(_category_assets(row.asset_category_uid)),
        "mapping_count": len(mappings),
        "asset_category": {
            "uid": str(category.uid),
            "unique_identifier": category.unique_identifier,
            "display_name": category.display_name,
            "description": category.description,
        },
    }


def list_derived_universe_views() -> list[dict[str, Any]]:
    return [
        view
        for row in list_derived_universes()
        if (view := get_derived_universe_view(row.uid)) is not None
    ]


def list_derived_universe_assets(value: uuid.UUID | str) -> list[dict[str, Any]]:
    row = get_derived_universe(value)
    if row is None:
        raise LookupError(f"Derived Universe {value!s} does not exist.")
    return _category_assets(row.asset_category_uid)


def update_derived_universe(
    value: uuid.UUID | str,
    *,
    name: str | None = None,
    is_locked: bool | None = None,
) -> dict[str, Any]:
    from msm.api.assets import AssetCategory

    row = get_derived_universe(value)
    if row is None:
        raise LookupError(f"Derived Universe {value!s} does not exist.")
    if name is not None:
        normalized = str(name).strip()
        if not normalized:
            raise ValueError("Derived Universe name must not be empty.")
        DerivedUniverse.update(row.uid, {"name": normalized})
        AssetCategory.update(row.asset_category_uid, {"display_name": normalized})
    if is_locked is not None:
        set_derived_universe_locked(row.uid, is_locked=is_locked)
    updated = get_derived_universe_view(row.uid)
    if updated is None:
        raise RuntimeError("Updated Derived Universe could not be read back.")
    return updated


def delete_derived_universe(value: uuid.UUID | str) -> dict[str, Any]:
    from msm.api.assets import AssetCategory
    from msm.repositories.asset_categories import (
        build_delete_asset_category_memberships_for_category_operation,
    )
    from msm.repositories.base import execute_markets_operation

    from src.assets.msm_runtime import create_universe_markets_runtime

    row = get_derived_universe(value)
    if row is None:
        raise LookupError(f"Derived Universe {value!s} does not exist.")
    runtime = create_universe_markets_runtime()
    operation = build_delete_asset_category_memberships_for_category_operation(
        runtime.context,
        category_uid=row.asset_category_uid,
    )
    execute_markets_operation(operation, context=runtime.context)
    DerivedUniverse.delete(row.uid)
    AssetCategory.delete(row.asset_category_uid)
    return {
        "derived_universe_uid": str(row.uid),
        "asset_category_uid": str(row.asset_category_uid),
        "deleted": True,
    }


__all__ = [
    "DERIVED_UNIVERSE_PREFIX",
    "DerivedUniversePlan",
    "build_derived_universe_plan",
    "category_identifier_for_derived_universe",
    "create_derived_universe",
    "delete_derived_universe",
    "execute_derived_universe_plan",
    "get_derived_universe_view",
    "list_derived_universe_assets",
    "list_derived_universe_views",
    "plan_derived_universe",
    "run_derived_universe",
    "update_derived_universe",
]
