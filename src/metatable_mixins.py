"""Project-local MetaTable mixins for binance-connectors.

Project-owned ms-markets extension tables declare an authored
``__markets_base_identifier__``. These local abstract mixins set the project namespace and storage app;
ms-markets then derives the namespaced ``__metatable_identifier__`` from the authored base. The
namespace is final: nothing in the environment overrides it.

Concrete project tables inherit these instead of the ms-markets mixins directly::

    class Foo(BinanceMarketsMetaTableMixin, ProjectBase):
        __markets_base_identifier__ = "Foo"

    class Bar(BinanceMarketsTimeIndexMetaTableMixin, ProjectBase):
        __markets_base_identifier__ = "BarTS"
"""

from __future__ import annotations

from typing import ClassVar

from msm.base import MarketsMetaTableMixin, MarketsTimeIndexMetaTableMixin
from sqlalchemy.orm import declared_attr

from metatables import schema_table_name
from src.settings import PROJECT_NAMESPACE, PROJECT_TABLE_APP


class BinanceMarketsMetaTableMixin(MarketsMetaTableMixin):
    """Project-owned non-time-index ms-markets MetaTable mixin."""

    __abstract__ = True
    __metatable_namespace__: ClassVar[str] = PROJECT_NAMESPACE
    __markets_storage_app__: ClassVar[str] = PROJECT_TABLE_APP


class BinanceMarketsTimeIndexMetaTableMixin(MarketsTimeIndexMetaTableMixin):
    """Project-owned time-indexed ms-markets MetaTable mixin."""

    __abstract__ = True
    __metatable_namespace__: ClassVar[str] = PROJECT_NAMESPACE
    __markets_storage_app__: ClassVar[str] = PROJECT_TABLE_APP


class ProjectStorageNameMixin:
    """Short, explicit physical table name: ``<PROJECT_TABLE_APP>__<concept>[_<cadence>]``.

    This mixin controls only physical storage naming. Logical identity remains the ms-markets
    namespaced identifier derived from ``__markets_base_identifier__``.

    Place this mixin **before** the ``BinanceMarkets*MetaTableMixin`` in the base list so it wins.
    """

    __project_storage_concept__: ClassVar[str]

    @declared_attr.directive
    def __tablename__(cls) -> str:
        concept = cls.__project_storage_concept__
        cadence = getattr(cls, "__cadence__", None)
        if cadence:
            concept = f"{concept}_{cadence}"
        return schema_table_name(PROJECT_TABLE_APP, concept)


__all__ = [
    "BinanceMarketsMetaTableMixin",
    "BinanceMarketsTimeIndexMetaTableMixin",
    "ProjectStorageNameMixin",
]
