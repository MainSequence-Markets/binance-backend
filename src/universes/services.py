"""Provider-neutral planning and execution for market-cap Universes."""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any, Protocol

from src.assets.binance_spot import build_currency_unique_identifier
from src.stablecoins import is_stablecoin_symbol
from src.universes.coinlore import CoinLoreMarketCapRecord, fetch_coinlore_market_caps
from src.universes.materialized import require_asset_universe_links
from src.universes.sources import UniverseSource, get_universe_source

UTC = dt.timezone.utc


class MarketCapProvider(Protocol):
    def __call__(
        self, *, top_n: int
    ) -> tuple[list[CoinLoreMarketCapRecord], list[dict[str, Any]]]: ...


@dataclass(frozen=True, slots=True)
class MarketCapUniversePlan:
    source_uid: str
    universe_uid: str | None
    asset_category_uid: str | None
    observed_at: dt.datetime
    provider: str
    denomination: str
    top_n: int
    excluded_currency_symbols: tuple[str, ...]
    selected_records: tuple[CoinLoreMarketCapRecord, ...]
    asset_identifiers_by_symbol: Mapping[str, str]
    asset_uids_by_symbol: Mapping[str, str]
    missing_asset_identifiers: tuple[str, ...]
    exclusions: tuple[dict[str, Any], ...]
    rejected_records: tuple[dict[str, Any], ...]
    collisions: Mapping[str, tuple[str, ...]]
    blockers: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "asset_identifiers_by_symbol",
            MappingProxyType(dict(self.asset_identifiers_by_symbol)),
        )
        object.__setattr__(
            self,
            "asset_uids_by_symbol",
            MappingProxyType(dict(self.asset_uids_by_symbol)),
        )
        object.__setattr__(
            self,
            "exclusions",
            tuple(MappingProxyType(dict(item)) for item in self.exclusions),
        )
        object.__setattr__(
            self,
            "rejected_records",
            tuple(MappingProxyType(dict(item)) for item in self.rejected_records),
        )
        object.__setattr__(
            self,
            "collisions",
            MappingProxyType({key: tuple(value) for key, value in self.collisions.items()}),
        )

    @property
    def selected_symbols(self) -> tuple[str, ...]:
        return tuple(record.symbol for record in self.selected_records)

    def has_blockers(self) -> bool:
        return bool(self.blockers)

    def summary(self) -> dict[str, Any]:
        return {
            "source_uid": self.source_uid,
            "universe_uid": self.universe_uid,
            "asset_category_uid": self.asset_category_uid,
            "observed_at": self.observed_at,
            "provider": self.provider,
            "denomination": self.denomination,
            "top_n": self.top_n,
            "excluded_currency_symbols": list(self.excluded_currency_symbols),
            "selected_symbol_count": len(self.selected_records),
            "selected_symbols": list(self.selected_symbols),
            "selected": [record.summary() for record in self.selected_records],
            "asset_identifiers_by_symbol": dict(self.asset_identifiers_by_symbol),
            "existing_asset_uids_by_symbol": dict(self.asset_uids_by_symbol),
            "assets_to_register": list(self.missing_asset_identifiers),
            "exclusions": [dict(item) for item in self.exclusions],
            "rejected_records": [dict(item) for item in self.rejected_records],
            "collisions": {key: list(value) for key, value in self.collisions.items()},
            "blockers": list(self.blockers),
            "can_execute": not self.blockers,
        }


def _binance_currency_symbols() -> set[str]:
    from src.assets.binance_spot_source import (
        fetch_binance_spot_exchange_info,
        load_binance_spot_symbols,
    )

    symbols = load_binance_spot_symbols(fetch_binance_spot_exchange_info())
    return {
        value.upper()
        for symbol in symbols
        for value in (symbol.base_asset, symbol.quote_asset)
    }


def _existing_assets(asset_identifiers: Sequence[str]) -> dict[str, Any]:
    from src.assets.msm_asset_registry import query_msm_assets_by_unique_identifier
    from src.assets.msm_runtime import create_universe_markets_runtime

    create_universe_markets_runtime()
    return query_msm_assets_by_unique_identifier(list(asset_identifiers))


def build_market_cap_universe_plan(
    source: UniverseSource,
    *,
    universe_uid: uuid.UUID | str | None = None,
    asset_category_uid: uuid.UUID | str | None = None,
    provider: MarketCapProvider = fetch_coinlore_market_caps,
    provider_records: Sequence[CoinLoreMarketCapRecord] | None = None,
    rejected_records: Sequence[dict[str, Any]] | None = None,
    binance_currency_symbols: set[str] | None = None,
    existing_assets_by_identifier: Mapping[str, Any] | None = None,
    observed_at: dt.datetime | None = None,
) -> MarketCapUniversePlan:
    """Build an immutable, read-only plan without registering or publishing anything."""
    if not source.enabled:
        raise ValueError(f"Universe source {source.uid!s} is disabled.")
    if source.source_kind != "market_cap" or source.provider != "coinlore":
        raise ValueError(
            f"Unsupported Universe source {source.source_kind!r}/{source.provider!r}."
        )
    if source.denomination != "USD":
        raise ValueError("CoinLore market-cap Universes require USD denomination.")

    if provider_records is None:
        records, rejected = provider(
            top_n=source.top_n + len(source.excluded_currency_symbols)
        )
    else:
        records = list(provider_records)
        rejected = list(rejected_records or ())

    by_symbol: dict[str, list[CoinLoreMarketCapRecord]] = defaultdict(list)
    for record in records:
        by_symbol[record.symbol].append(record)
    collisions = {
        symbol: tuple(sorted(record.provider_id for record in symbol_records))
        for symbol, symbol_records in by_symbol.items()
        if len({record.provider_id for record in symbol_records}) > 1
    }

    catalog = (
        binance_currency_symbols
        if binance_currency_symbols is not None
        else _binance_currency_symbols()
    )
    catalog = {symbol.upper() for symbol in catalog}

    exclusions: list[dict[str, Any]] = []
    eligible: list[CoinLoreMarketCapRecord] = []
    excluded_currency_symbols = set(source.excluded_currency_symbols)
    for record in records:
        if record.symbol in excluded_currency_symbols:
            exclusions.append(
                {"symbol": record.symbol, "reason": "excluded_currency_symbol"}
            )
            continue
        if record.symbol in collisions:
            continue
        if source.exclude_stablecoins and is_stablecoin_symbol(record.symbol):
            exclusions.append({"symbol": record.symbol, "reason": "stablecoin"})
            continue
        if record.symbol not in catalog:
            exclusions.append({"symbol": record.symbol, "reason": "not_in_binance_catalog"})
            continue
        eligible.append(record)
    eligible.sort(key=lambda item: (item.rank, item.provider_id))
    selected = tuple(eligible[: source.top_n])

    identifiers = {
        record.symbol: build_currency_unique_identifier(record.symbol) for record in selected
    }
    existing = (
        dict(existing_assets_by_identifier)
        if existing_assets_by_identifier is not None
        else _existing_assets(list(identifiers.values()))
    )
    blockers: list[str] = []
    blocking_collisions = {
        symbol
        for symbol, symbol_records in by_symbol.items()
        if symbol in collisions and min(record.rank for record in symbol_records) <= source.top_n
        and symbol not in excluded_currency_symbols
        and not (source.exclude_stablecoins and is_stablecoin_symbol(symbol))
    }
    if blocking_collisions:
        blockers.append(
            "CoinLore returned ambiguous top-ranked symbols: "
            + ", ".join(sorted(blocking_collisions))
            + "."
        )
    if len(selected) < source.top_n:
        blockers.append(
            f"CoinLore bounded scan produced {len(selected)} eligible symbols; "
            f"{source.top_n} are required."
        )
    wrong_types = sorted(
        identifier
        for identifier in identifiers.values()
        if (asset := existing.get(identifier)) is not None
        and getattr(asset, "asset_type", None) != "currency"
    )
    if wrong_types:
        blockers.append(
            "Existing assets conflict with required currency type: " + ", ".join(wrong_types) + "."
        )
    asset_uids = {
        symbol: str(existing[identifier].uid)
        for symbol, identifier in identifiers.items()
        if identifier in existing and getattr(existing[identifier], "asset_type", None) == "currency"
    }
    missing = tuple(identifier for identifier in identifiers.values() if identifier not in existing)
    resolved_observed_at = observed_at or dt.datetime.now(UTC)
    if resolved_observed_at.tzinfo is None:
        resolved_observed_at = resolved_observed_at.replace(tzinfo=UTC)
    else:
        resolved_observed_at = resolved_observed_at.astimezone(UTC)
    return MarketCapUniversePlan(
        source_uid=str(source.uid),
        universe_uid=str(universe_uid) if universe_uid is not None else None,
        asset_category_uid=str(asset_category_uid) if asset_category_uid is not None else None,
        observed_at=resolved_observed_at,
        provider=source.provider,
        denomination=source.denomination,
        top_n=source.top_n,
        excluded_currency_symbols=source.excluded_currency_symbols,
        selected_records=selected,
        asset_identifiers_by_symbol=identifiers,
        asset_uids_by_symbol=asset_uids,
        missing_asset_identifiers=missing,
        exclusions=tuple(exclusions),
        rejected_records=tuple(rejected),
        collisions=collisions,
        blockers=tuple(blockers),
    )


def preview_universe_source(source_uid: uuid.UUID | str) -> MarketCapUniversePlan:
    source = get_universe_source(source_uid)
    if source is None:
        raise LookupError(f"Universe source {source_uid!s} does not exist.")
    return build_market_cap_universe_plan(source)


def plan_asset_universe(universe_uid: uuid.UUID | str) -> MarketCapUniversePlan:
    universe, source, _ = require_asset_universe_links(universe_uid)
    if not universe.is_active:
        raise ValueError(f"Asset Universe {universe_uid!s} is inactive.")
    return build_market_cap_universe_plan(
        source,
        universe_uid=universe.uid,
        asset_category_uid=universe.asset_category_uid,
    )


def _register_missing_currencies(plan: MarketCapUniversePlan) -> MarketCapUniversePlan:
    from src.assets.msm_asset_registry import (
        MsmAssetRegistrationDefinition,
        MsmAssetTypeDefinition,
        ensure_msm_assets,
    )
    from src.assets.msm_runtime import create_universe_markets_runtime
    from src.settings import BINANCE_EXCHANGE_CODE

    create_universe_markets_runtime()
    existing = _existing_assets(list(plan.asset_identifiers_by_symbol.values()))
    result = ensure_msm_assets(
        [
            MsmAssetRegistrationDefinition(
                unique_identifier=identifier,
                asset_type="currency",
                snapshot={
                    "symbol": symbol,
                    "exchange_code": BINANCE_EXCHANGE_CODE,
                    "asset_ticker_group_id": symbol[:12],
                },
            )
            for symbol, identifier in plan.asset_identifiers_by_symbol.items()
        ],
        asset_types=[
            MsmAssetTypeDefinition(
                asset_type="currency",
                display_name="Currency",
                description="A currency or cryptoasset used as an instrument component.",
            )
        ],
        existing_assets_by_unique_identifier=existing,
    )
    asset_uids = {
        symbol: str(result.assets_by_unique_identifier[identifier].uid)
        for symbol, identifier in plan.asset_identifiers_by_symbol.items()
    }
    return replace(plan, asset_uids_by_symbol=asset_uids, missing_asset_identifiers=())


def execute_asset_universe_plan(plan: MarketCapUniversePlan) -> dict[str, Any]:
    """Register currencies, replace membership once, then publish the same observation plan."""
    from msm.api.assets import AssetCategory

    from src.data_nodes.base_currency_market_cap import (
        BaseCurrencyMarketCapConfig,
        CoinLoreBaseCurrencyMarketCap,
    )

    if plan.universe_uid is None or plan.asset_category_uid is None:
        raise ValueError("Universe execution requires a registered Asset Universe plan.")
    if plan.blockers:
        raise ValueError("Universe plan is blocked: " + " ".join(plan.blockers))
    executable = _register_missing_currencies(plan)
    asset_uids = [
        uuid.UUID(executable.asset_uids_by_symbol[record.symbol])
        for record in executable.selected_records
    ]
    memberships = AssetCategory.replace_memberships(
        category_uid=executable.asset_category_uid,
        asset_uids=asset_uids,
    )
    node = CoinLoreBaseCurrencyMarketCap(
        config=BaseCurrencyMarketCapConfig(universe_uid=uuid.UUID(executable.universe_uid)),
        prepared_plan=executable,
    )
    error_on_last_update, frame = node.run()
    if error_on_last_update:
        raise RuntimeError(
            f"Market-cap publication failed for Asset Universe {executable.universe_uid}."
        )
    output_uid = node.output_table.get_meta_table_uid()
    result = executable.summary()
    result.update(
        {
            "executed": True,
            "membership_count": len(memberships),
            "published_row_count": 0 if frame is None else len(frame.index),
            "output_table_uid": str(output_uid),
            "output_table_identifier": node.output_table.__metatable_identifier__,
        }
    )
    return result


def run_asset_universe(
    universe_uid: uuid.UUID | str, *, execute: bool = False
) -> dict[str, Any]:
    plan = plan_asset_universe(universe_uid)
    if not execute:
        return {**plan.summary(), "executed": False}
    return execute_asset_universe_plan(plan)


__all__ = [
    "MarketCapProvider",
    "MarketCapUniversePlan",
    "build_market_cap_universe_plan",
    "execute_asset_universe_plan",
    "plan_asset_universe",
    "preview_universe_source",
    "run_asset_universe",
]
