"""Project-owned ms-markets MetaTable mixins for binance-connectors.

These register every project-owned table in this project's MetaTables namespace,
``binance-connectors`` (ms-markets ADR 0047, decision 4), and set the physical-table *app segment*
so tables are named ``binance_v2__<table>`` instead of the library default
``ms_markets__<table>``. ms-markets prefixes each authored identifier with the namespace
(``binance-connectors.<identifier>``); physical names, schema and constraint naming are unchanged.
The namespace is final: since ms-markets 5.0.0 nothing in the environment overrides it.

Inheriting ``mainsequence.markets`` from the ms-markets mixins was the extension defect ADR 0047
withdraws: it made these tables Markets tables, so the remote row backend would have sent their
row calls to the Markets API.

Use:
- ``BinanceMarketsMetaTableMixin`` for regular (non-time-indexed) MetaTables (e.g. account detail
  sidecars).
- ``BinanceMarketsTimeIndexMetaTableMixin`` for storage-first time-indexed DataNode storage classes.
The models themselves are declared on ``binance_connectors.base.ProjectBase``.

Models declare their physical names with ``__tablename__ = schema_table_name(PROJECT_TABLE_APP, ...)``.
"""

from __future__ import annotations

from typing import ClassVar

from msm.base import MarketsMetaTableMixin, MarketsTimeIndexMetaTableMixin

from binance_connectors.settings import PROJECT_NAMESPACE, PROJECT_NAMESPACE_SLUG

# Physical-table app segment for this project's MetaTables.
PROJECT_TABLE_APP = PROJECT_NAMESPACE_SLUG


class BinanceMarketsMetaTableMixin(MarketsMetaTableMixin):
    """Regular markets MetaTable mixin in this project's namespace and table-name app segment."""

    __abstract__ = True
    __metatable_namespace__: ClassVar[str] = PROJECT_NAMESPACE
    __markets_storage_app__: ClassVar[str] = PROJECT_TABLE_APP


class BinanceMarketsTimeIndexMetaTableMixin(MarketsTimeIndexMetaTableMixin):
    """Time-indexed (storage-first) markets MetaTable mixin in this project's namespace."""

    __abstract__ = True
    __metatable_namespace__: ClassVar[str] = PROJECT_NAMESPACE
    __markets_storage_app__: ClassVar[str] = PROJECT_TABLE_APP


__all__ = [
    "PROJECT_NAMESPACE",
    "PROJECT_TABLE_APP",
    "BinanceMarketsMetaTableMixin",
    "BinanceMarketsTimeIndexMetaTableMixin",
]
