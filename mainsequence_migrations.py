"""Project-local SDK MetaTable migration provider for binance-connectors.

The Main Sequence SDK owns MetaTable schema/registration through
``mainsequence.meta_tables.migrations.AlembicMetaTableMigration``. This module exposes the
``migration`` provider the SDK auto-discovers (``mainsequence_migrations:migration``) so the
project's own MetaTables are registered/finalized by the SDK migration engine — not at runtime and
not through hand-authored platform DDL. See ADR 0006.

Project-owned MetaTables registered here:

- the Binance bar StorageTables (one kline + one trade-time table per supported frequency, plus the
  fixed-identity trade-imbalance table) from ``src.data_nodes.binance_bars_storage``
- the ``BinanceAssetCharacteristics`` sidecar table

Apply with the SDK CLI before any runtime use::

    mainsequence migrations upgrade --to head
"""

from __future__ import annotations

from mainsequence.meta_tables.migrations import (
    AlembicMetaTableMigration,
    AlembicVersionMetaTable,
)
from msm.base import MARKETS_SCHEMA, MarketsBase, markets_identifier, markets_namespace

from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
from src.data_nodes.binance_bars_storage import binance_bars_storage_models

MIGRATION_NAMESPACE = "binance-connectors"


class BinanceConnectorsAlembicVersion(AlembicVersionMetaTable):
    """Catalog pointer to the project's Alembic revision-state table."""

    __metatable_namespace__ = markets_namespace()
    __metatable_identifier__ = markets_identifier("binance_connectors.alembic_version")
    __alembic_version_schema__ = MARKETS_SCHEMA
    __alembic_version_table_name__ = "binance_connectors_alembic_version"
    __alembic_version_column_name__ = "version_num"


def _project_metatable_models() -> list[type]:
    """The fixed model set the SDK migration engine registers for this project."""

    return [
        *binance_bars_storage_models(),
        BinanceAssetCharacteristicsTable,
    ]


migration = AlembicMetaTableMigration(
    package="binance_connectors",
    migration_namespace=MIGRATION_NAMESPACE,
    script_location="migrations",
    target_metadata=MarketsBase.metadata,
    alembic_registry=BinanceConnectorsAlembicVersion,
    metatable_models=_project_metatable_models(),
)


__all__ = [
    "BinanceConnectorsAlembicVersion",
    "migration",
]
