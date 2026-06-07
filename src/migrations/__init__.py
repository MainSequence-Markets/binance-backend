"""Project-local SDK MetaTable migration provider for binance-connectors (namespace-aware).

The Main Sequence SDK owns MetaTable schema/registration through
``mainsequence.meta_tables.migrations.AlembicMetaTableMigration``. This package exposes the
``migration`` provider so the project's own MetaTables are registered/finalized by the SDK migration
engine — not at runtime and not through hand-authored platform DDL. See ADR 0006.

Namespace-aware (mirrors the ms-markets provider): the active markets namespace
(``MSM_AUTO_REGISTER_NAMESPACE``) selects a per-namespace Alembic version location
(``migrations:versions/<slug>``) and suffixes the Alembic version table name, so each namespace keeps
an independent revision history and version table. Project-owned MetaTables are collected in
``migrations/registry.py``.

This project's importable code lives under ``src/`` (imported with the ``src.`` prefix), so the SDK's
conventional auto-discovery does not find this provider. Pass it explicitly::

    mainsequence migrations upgrade --provider src.migrations:migration head
"""

from __future__ import annotations

import hashlib
import re

from mainsequence.meta_tables import (
    POSTGRES_IDENTIFIER_MAX_LENGTH,
    bounded_identifier,
    schema_table_name,
)
from mainsequence.meta_tables.migrations import (
    AlembicMetaTableMigration,
    AlembicVersionMetaTable,
)
from msm.base import (
    MARKETS_SCHEMA,
    MarketsBase,
)
from msm.settings import (
    markets_auto_register_namespace,
    markets_identifier,
    markets_namespace,
)

from src.settings import PROJECT_NAMESPACE, PROJECT_NAMESPACE_SLUG, PROJECT_TABLE_APP

from .registry import metatable_provider_models

NAMESPACE_VERSION_LOCATION_PREFIX = "src.migrations:versions"


def namespace_version_slug(namespace: str | None) -> str:
    """Return the deterministic filesystem slug for one migration namespace."""

    if namespace is None or namespace.strip() == "":
        return "default"

    slug = re.sub(r"[^0-9a-zA-Z]+", "_", namespace.strip().lower())
    slug = re.sub(r"_+", "_", slug).strip("_")
    if not slug:
        raise ValueError("Migration namespace slug cannot be empty.")
    if len(slug) <= 48:
        return slug

    digest = hashlib.sha1(namespace.encode("utf-8")).hexdigest()[:10]
    return f"{slug[:37].rstrip('_')}_{digest}"


def active_namespace_version_slug() -> str:
    """Slug for the active MSM auto-register namespace (``MSM_AUTO_REGISTER_NAMESPACE``)."""

    return namespace_version_slug(markets_auto_register_namespace())


def active_namespace_version_location() -> str:
    """Active per-namespace Alembic version location, e.g. ``migrations:versions/default``."""

    return f"{NAMESPACE_VERSION_LOCATION_PREFIX}/{active_namespace_version_slug()}"


# Alembic builds the version table's primary-key constraint name as
# ``f"{version_table}_pkc"`` on a convention-less ``MetaData`` (alembic/ddl/impl.py),
# so it bypasses the SDK ``sqlalchemy_naming_convention`` and is never truncated.
# The version-table name must therefore reserve room for that 4-char suffix within
# Postgres's identifier limit; otherwise ``CREATE TABLE`` for a long namespaced
# version table fails with ``IdentifierError`` (constraint name > 63 chars).
ALEMBIC_PK_CONSTRAINT_SUFFIX = "_pkc"
ALEMBIC_VERSION_TABLE_MAX_LENGTH = POSTGRES_IDENTIFIER_MAX_LENGTH - len(
    ALEMBIC_PK_CONSTRAINT_SUFFIX
)


def alembic_version_table_name(namespace: str | None) -> str:
    """Namespace-scoped Alembic version table name built with the SDK util.

    Uses ``schema_table_name`` (the SDK ``app__concept__suffix`` namer), then bounds
    the result with ``bounded_identifier`` so the Alembic-derived ``_pkc`` primary-key
    constraint name also fits Postgres's 63-char identifier limit.
    """

    name = schema_table_name(
        PROJECT_TABLE_APP,
        "alembic_version",
        suffix=namespace,
    )
    if len(name) <= ALEMBIC_VERSION_TABLE_MAX_LENGTH:
        return name
    return bounded_identifier(name, max_length=ALEMBIC_VERSION_TABLE_MAX_LENGTH)


class BinanceConnectorsAlembicVersion(AlembicVersionMetaTable):
    """Catalog pointer to the project's namespace-scoped Alembic revision-state table."""

    __metatable_namespace__ = markets_namespace()
    __metatable_identifier__ = markets_identifier(f"{PROJECT_NAMESPACE_SLUG}.alembic_version")
    __alembic_version_schema__ = MARKETS_SCHEMA
    __alembic_version_table_name__ = alembic_version_table_name(
        markets_auto_register_namespace()
    )
    __alembic_version_column_name__ = "version_num"


migration = AlembicMetaTableMigration(
    package="src.migrations",
    migration_namespace=PROJECT_NAMESPACE,
    script_location="src.migrations:",
    version_locations=[active_namespace_version_location()],
    version_path=active_namespace_version_location(),
    target_metadata=MarketsBase.metadata,
    alembic_registry=BinanceConnectorsAlembicVersion,
    metatable_models=metatable_provider_models(),
)


__all__ = [
    "BinanceConnectorsAlembicVersion",
    "active_namespace_version_location",
    "active_namespace_version_slug",
    "alembic_version_table_name",
    "migration",
    "namespace_version_slug",
]
