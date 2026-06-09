"""Dynamic migration provider for Binance portfolio interpolated-price storage."""

from __future__ import annotations

from mainsequence.meta_tables.migrations import (
    build_metatable_migration_provider,
    metadata_for_models,
)

from src.migrations import SHARED_PROVIDER_KWARGS
from src.portfolios.interpolated_prices_schema import dynamic_storage_from_env

DYNAMIC_INTERPOLATED_PRICES_STORAGE = dynamic_storage_from_env()
_provider_kwargs = dict(SHARED_PROVIDER_KWARGS)
_provider_kwargs["target_metadata"] = metadata_for_models(
    [DYNAMIC_INTERPOLATED_PRICES_STORAGE]
)

migration = build_metatable_migration_provider(
    **_provider_kwargs,
    metatable_models=[DYNAMIC_INTERPOLATED_PRICES_STORAGE],
)

__all__ = ["DYNAMIC_INTERPOLATED_PRICES_STORAGE", "migration"]
