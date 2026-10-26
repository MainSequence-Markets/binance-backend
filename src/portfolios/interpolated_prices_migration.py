"""Dynamic migration provider for Binance portfolio interpolated-price storage.

The storage class is built at import from ``BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID`` and
``BINANCE_PORTFOLIO_SOURCE_CADENCE`` (plus the optional upsample frequency and interpolation rule).
``binance-connectors portfolio prepare-interpolated-prices`` sets them for the local runtime, and
the deployment migration Job (``src/jobs/migrate_binance_connectors.py``) sets them for hosted
environments. The provider shares the ``src.migrations:migration`` history and version table.
The storage is this connector's own (``binance_connectors__interpolated_prices__<suffix>`` in the
``binance-connectors`` namespace, ms-markets ADR 0047); ``AssetTable`` is only its foreign-key
target and is never migrated or attached here.
"""

from __future__ import annotations

from msm.models import AssetTable

from metatables.migrations import (
    build_metatable_migration_provider,
    metadata_for_models,
)
from src.migrations import SHARED_PROVIDER_KWARGS
from src.portfolios.interpolated_prices_schema import dynamic_storage_from_env

DYNAMIC_INTERPOLATED_PRICES_STORAGE = dynamic_storage_from_env()


def _target_metadata():
    """Metadata for Alembic autogenerate, including FK dependencies only."""

    return metadata_for_models([DYNAMIC_INTERPOLATED_PRICES_STORAGE, AssetTable])


def _include_object(object_, name, type_, reflected, compare_to):
    """Keep ``AssetTable`` available for FK resolution without migrating it."""

    asset_table_name = AssetTable.__table__.name
    if type_ == "table" and name == asset_table_name:
        return False

    table = getattr(object_, "table", None)
    if getattr(table, "name", None) == asset_table_name:
        return False

    return True


_provider_kwargs = dict(SHARED_PROVIDER_KWARGS)
_provider_kwargs["target_metadata"] = _target_metadata()

migration = build_metatable_migration_provider(
    **_provider_kwargs,
    metatable_models=[DYNAMIC_INTERPOLATED_PRICES_STORAGE],
    include_object_hook=_include_object,
)

__all__ = ["DYNAMIC_INTERPOLATED_PRICES_STORAGE", "migration"]
