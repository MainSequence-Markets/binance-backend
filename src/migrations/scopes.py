"""Scoped migration providers — generate a revision for a chosen subset of project tables.

`mainsequence migrations revision --provider src.migrations:migration` autogenerates **all** project
tables. This module builds providers scoped to a named subset so a revision creates only the tables we
want (avoiding DB clutter). Scoped providers reuse the **same** version table + locations as the full
``migration`` (``SHARED_PROVIDER_KWARGS``) — only ``metatable_models`` differs — so scoped revisions
chain in one ordered history. The ``migrations revision`` wrapper CLI drives this.

Scope tokens: named groups (``assets``, ``accounts``, ``portfolio``, ``bars``, ``bars:imbalance``,
``all``), per-frequency bars (``bars:1d`` …), or an explicit ``__metatable_identifier__``.
"""

from __future__ import annotations

from typing import Any

from mainsequence.meta_tables.migrations import build_metatable_migration_provider

from .registry import metatable_provider_models


def _scope_groups() -> dict[str, list[type]]:
    """Named scope groups → the project models they include (deferred imports; offline-safe)."""

    from src.account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )
    from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
    from src.data_nodes.binance_bars_storage import (
        SUPPORTED_BAR_FREQUENCIES,
        BinanceTradeImbalanceBarsStorage,
        binance_bars_storage_models,
        kline_bars_storage,
        trade_time_bars_storage,
    )
    from src.portfolios.market_cap_series import BinanceMarketCapStorage

    groups: dict[str, list[type]] = {
        "assets": [BinanceAssetCharacteristicsTable],
        "accounts": [BinanceSpotAccountDetails, BinanceFuturesAccountDetail],
        "portfolio": [BinanceMarketCapStorage],
        "bars": list(binance_bars_storage_models()),
        "bars:imbalance": [BinanceTradeImbalanceBarsStorage],
        "all": list(metatable_provider_models()),
    }
    for freq in SUPPORTED_BAR_FREQUENCIES:
        groups[f"bars:{freq}"] = [kline_bars_storage(freq), trade_time_bars_storage(freq)]
    return groups


def scope_names() -> list[str]:
    """Sorted list of known scope group names (for help text / errors)."""

    return sorted(_scope_groups())


def resolve_scope(selection: list[str]) -> list[type]:
    """Resolve scope tokens (group names / ``bars:<freq>`` / explicit identifiers) to a model subset."""

    from msm.settings import markets_namespace

    groups = _scope_groups()
    # Key explicit identifiers by both the namespaced ``__metatable_identifier__`` and its authored tail
    # (e.g. "mainsequence.examples.BinanceMarketCapTS" and "BinanceMarketCapTS").
    namespace_prefix = f"{markets_namespace()}."
    by_identifier: dict[str, type] = {}
    for model in metatable_provider_models():
        identifier = str(model.__metatable_identifier__)
        by_identifier[identifier] = model
        if identifier.startswith(namespace_prefix):
            by_identifier[identifier[len(namespace_prefix):]] = model

    resolved: list[type] = []
    seen: set[type] = set()
    unknown: list[str] = []
    for raw in selection:
        token = raw.strip()
        if not token:
            continue
        models = groups.get(token)
        if models is None and token in by_identifier:
            models = [by_identifier[token]]
        if models is None:
            unknown.append(token)
            continue
        for model in models:
            if model not in seen:
                seen.add(model)
                resolved.append(model)

    if unknown:
        raise ValueError(
            f"Unknown migration scope(s): {', '.join(unknown)}. "
            f"Known groups: {', '.join(scope_names())}; or an explicit table identifier."
        )
    if not resolved:
        raise ValueError("Migration scope resolved to no tables.")
    return resolved


def build_scoped_provider(models: list[type]) -> Any:
    """Provider scoped to ``models``, sharing the full provider's version table + locations."""

    from . import SHARED_PROVIDER_KWARGS

    return build_metatable_migration_provider(
        **SHARED_PROVIDER_KWARGS,
        metatable_models=list(models),
    )


# Set in-process by the wrapper CLI before invoking the SDK revision: the SDK resolves a provider
# reference to an AlembicMetaTableMigration **object** (not a factory), so we stash the scoped object
# here and point ``--provider src.migrations.scopes:active_scoped_provider`` at it.
active_scoped_provider: Any = None


__all__ = [
    "active_scoped_provider",
    "build_scoped_provider",
    "resolve_scope",
    "scope_names",
]
