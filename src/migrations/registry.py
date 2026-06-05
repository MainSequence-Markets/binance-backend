"""Project-owned MetaTable models managed by the SDK Alembic migration provider.

Mirrors the ms-markets ``migrations/registry.py`` pattern: collect the project's MetaTable models,
keep only the SDK-managed metatable contracts, and dedupe by ``__metatable_identifier__`` (raising on
a duplicate identifier or a missing one). The deduped tuple is what ``migrations:migration`` registers.
"""

from __future__ import annotations

from collections.abc import Iterable

from mainsequence.meta_tables import PlatformManagedMetaTable, PlatformTimeIndexMetaTable
from msm.base import MarketsBase


def _metatable_provider_model_sources() -> list[type[MarketsBase]]:
    """The project-owned MetaTable models the SDK Alembic provider manages."""

    from src.account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )
    from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
    from src.data_nodes.binance_bars_storage import binance_bars_storage_models

    return [
        *binance_bars_storage_models(),
        BinanceAssetCharacteristicsTable,
        BinanceSpotAccountDetails,
        BinanceFuturesAccountDetail,
    ]


def _is_metatable_provider_model(model: type[MarketsBase]) -> bool:
    return issubclass(model, (PlatformManagedMetaTable, PlatformTimeIndexMetaTable))


def _dedupe_metatable_provider_models(
    models: Iterable[type[MarketsBase]],
) -> tuple[type[MarketsBase], ...]:
    deduped: list[type[MarketsBase]] = []
    seen_models: set[type[MarketsBase]] = set()
    model_by_identifier: dict[str, type[MarketsBase]] = {}

    for model in models:
        if not isinstance(model, type) or not issubclass(model, MarketsBase):
            continue
        if not _is_metatable_provider_model(model):
            continue
        identifier = str(getattr(model, "__metatable_identifier__", "") or "")
        if not identifier:
            raise ValueError(f"Migration model {model.__name__} is missing an identifier.")
        existing = model_by_identifier.get(identifier)
        if existing is not None and existing is not model:
            raise ValueError(
                "Duplicate MetaTable provider model identifier "
                f"{identifier!r} for {existing.__name__} and {model.__name__}."
            )
        model_by_identifier[identifier] = model
        if model in seen_models:
            continue
        seen_models.add(model)
        deduped.append(model)

    return tuple(deduped)


METATABLE_PROVIDER_MODELS: tuple[type[MarketsBase], ...] = _dedupe_metatable_provider_models(
    _metatable_provider_model_sources()
)
"""Project-owned MetaTable models managed by the SDK Alembic provider."""


def metatable_provider_models() -> list[type[MarketsBase]]:
    """Return the project-owned MetaTable provider model scope."""

    return list(METATABLE_PROVIDER_MODELS)


__all__ = [
    "METATABLE_PROVIDER_MODELS",
    "metatable_provider_models",
]
