"""Project-local MetaTable migration provider for binance-connectors.

Built on the ``metatables.migrations`` builders: ``build_alembic_version_metatable`` and
``build_metatable_migration_provider``. The project supplies its own parameters: the
``binance_connectors`` table app (``PROJECT_TABLE_APP``), the ``src.``-prefixed script and version
locations, and its model scope. Every table is declared on ``ProjectBase``, whose metadata holds no
Markets table. Local development runs it with
``metatables --local migrations upgrade --provider src.migrations:migration``; hosted environments
are migrated by the deployment workflow's migration Job (``src/jobs/migrate_binance_connectors.py``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from msm.base import MARKETS_SCHEMA

from metatables import POSTGRES_IDENTIFIER_MAX_LENGTH, bounded_identifier, schema_table_name
from metatables.migrations import (
    build_alembic_version_metatable,
    build_metatable_migration_provider,
)
from src.base import ProjectBase
from src.migrations.registry import metatable_provider_models
from src.settings import PROJECT_NAMESPACE, PROJECT_NAMESPACE_SLUG, PROJECT_TABLE_APP


def _alembic_version_table_name() -> str:
    """The Alembic version table's name under the project app.

    The builder does not reserve room for Alembic's hard-coded ``f"{version_table}_pkc"`` primary
    key name, so the name is bounded to ``63 - len("_pkc")`` characters here.
    """

    return bounded_identifier(
        schema_table_name(PROJECT_TABLE_APP, "alembic_version"),
        max_length=POSTGRES_IDENTIFIER_MAX_LENGTH - len("_pkc"),
    )


BinanceConnectorsAlembicVersion = build_alembic_version_metatable(
    class_name="BinanceConnectorsAlembicVersion",
    namespace=PROJECT_NAMESPACE,
    identifier=f"{PROJECT_NAMESPACE_SLUG}.alembic_version",
    schema=MARKETS_SCHEMA,
    table_name=_alembic_version_table_name(),
)


def include_only(models: Iterable[type[Any]]) -> Callable[..., bool]:
    """An Alembic include hook that compares only the tables of ``models``.

    ``ProjectBase.metadata`` also holds tables the provider does not own a revision for: the kline
    and trade-imbalance bars, and the trade-time bars of every frequency but 1d.
    """

    table_names = frozenset(model.__table__.name for model in models)

    def include_object(
        object_: Any, name: str, type_: str, reflected: bool, compare_to: Any
    ) -> bool:
        del reflected, compare_to
        table_name = name if type_ == "table" else getattr(object_.table, "name", None)
        return table_name in table_names

    return include_object


# Shared by the full provider and every scoped provider (src/migrations/scopes.py): only the models
# differ, so all revisions chain in one history and one version table.
SHARED_PROVIDER_KWARGS = {
    "package": "src",
    "migration_namespace": PROJECT_NAMESPACE,
    "script_location": "src.migrations:",
    "version_location_prefix": "src.migrations:versions",
    "target_metadata": ProjectBase.metadata,
    "alembic_registry": BinanceConnectorsAlembicVersion,
}


migration = build_metatable_migration_provider(
    **SHARED_PROVIDER_KWARGS,
    metatable_models=metatable_provider_models(),
    include_object_hook=include_only(metatable_provider_models()),
)


__all__ = [
    "BinanceConnectorsAlembicVersion",
    "SHARED_PROVIDER_KWARGS",
    "include_only",
    "migration",
]
