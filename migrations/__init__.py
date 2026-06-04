"""Project-local SDK MetaTable migration provider for binance-connectors.

The Main Sequence SDK owns MetaTable schema/registration through
``mainsequence.meta_tables.migrations.AlembicMetaTableMigration``. This package exposes the
``migration`` provider so the project's own MetaTables are registered/finalized by the SDK migration
engine — not at runtime and not through hand-authored platform DDL. See ADR 0006.

Project-owned MetaTables registered here:

- the Binance bar StorageTables (one kline + one trade-time table per supported frequency, plus the
  fixed-identity trade-imbalance table) from ``src.data_nodes.binance_bars_storage``
- the ``BinanceAssetCharacteristics`` sidecar table

This project's importable code lives under ``src/`` (there is no top-level ``binance_connectors``
package), so the SDK's conventional auto-discovery does not find this provider. Pass it explicitly::

    mainsequence migrations upgrade --provider migrations:migration --to head
"""

from __future__ import annotations

from mainsequence.meta_tables.migrations import (
    AlembicMetaTableMigration,
    AlembicVersionMetaTable,
)
from msm.base import MARKETS_SCHEMA, MarketsBase, markets_identifier, markets_namespace

from src.account.binance_account_details import (
    BinanceFuturesAccountDetail,
    BinanceSpotAccountDetails,
)
from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
from src.data_nodes.binance_bars_storage import binance_bars_storage_models
from src.settings import PROJECT_NAMESPACE, PROJECT_NAMESPACE_SLUG


class BinanceConnectorsAlembicVersion(AlembicVersionMetaTable):
    """Catalog pointer to the project's Alembic revision-state table."""

    __metatable_namespace__ = markets_namespace()
    __metatable_identifier__ = markets_identifier(f"{PROJECT_NAMESPACE_SLUG}.alembic_version")
    __alembic_version_schema__ = MARKETS_SCHEMA
    __alembic_version_table_name__ = f"{PROJECT_NAMESPACE_SLUG}_alembic_version"
    __alembic_version_column_name__ = "version_num"


def _project_metatable_models() -> list[type]:
    """The fixed model set the SDK migration engine registers for this project."""

    return [
        *binance_bars_storage_models(),
        BinanceAssetCharacteristicsTable,
        BinanceSpotAccountDetails,
        BinanceFuturesAccountDetail,
    ]


migration = AlembicMetaTableMigration(
    package="migrations",
    migration_namespace=PROJECT_NAMESPACE,
    script_location="migrations",
    target_metadata=MarketsBase.metadata,
    alembic_registry=BinanceConnectorsAlembicVersion,
    metatable_models=_project_metatable_models(),
)


__all__ = [
    "BinanceConnectorsAlembicVersion",
    "migration",
]
