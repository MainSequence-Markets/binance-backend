"""Project-local MetaTable mixins for binance-connectors.

Thin subclasses of the ms-markets mixins that set the physical table-name *app* segment to the
project's own app via the SDK's first-class ``__markets_storage_app__`` hook (ms-markets >= 0.0.39),
instead of the shared ``ms_markets`` app. Everything else — the logical/catalog/runtime identity
(``__metatable_identifier__``), registration, schema, namespace, and constraint naming — is inherited
from ms-markets unchanged.

Concrete project tables inherit these instead of the ms-markets mixins directly::

    class Foo(BinanceMarketsMetaTableMixin, MarketsBase):
        __metatable_identifier__ = "Foo"

    class Bar(BinanceMarketsTimeIndexMetaTableMixin, MarketsBase):
        __metatable_identifier__ = "bar"
"""

from __future__ import annotations

from typing import ClassVar

from mainsequence.meta_tables import schema_table_name
from msm.base import MarketsMetaTableMixin, MarketsTimeIndexMetaTableMixin
from msm.settings import markets_auto_register_namespace
from sqlalchemy.orm import declared_attr

from src.settings import PROJECT_TABLE_APP


class BinanceMarketsMetaTableMixin(MarketsMetaTableMixin):
    """``MarketsMetaTableMixin`` whose physical tables use the project app segment."""

    __abstract__ = True
    __markets_storage_app__: ClassVar[str] = PROJECT_TABLE_APP


class BinanceMarketsTimeIndexMetaTableMixin(MarketsTimeIndexMetaTableMixin):
    """``MarketsTimeIndexMetaTableMixin`` whose physical tables use the project app segment."""

    __abstract__ = True
    __markets_storage_app__: ClassVar[str] = PROJECT_TABLE_APP


class ProjectStorageNameMixin:
    """Short, explicit physical table name: ``<PROJECT_TABLE_APP>__<concept>[_<cadence>]__<namespace>``.

    The SDK derives the physical name's *concept* from the **namespaced** ``__metatable_identifier__``
    (e.g. ``mainsequence.examples.binance_1m_kline_bars``) plus a namespace *suffix* — both too long, so
    it truncates to ``mainsequence_ex_<hash>__quence_examples`` (the namespace twice, the real id hashed
    away, the frequency lost). There is no SDK hook to shorten the concept, so we set ``__tablename__``
    ourselves from an explicit ``__project_storage_concept__`` (plus ``__cadence__`` for per-frequency
    tables). Logical identity (``__metatable_identifier__``) is unchanged — only the physical name format.

    Place this mixin **before** the ``BinanceMarkets*MetaTableMixin`` in the base list so it wins.
    """

    __project_storage_concept__: ClassVar[str]

    @declared_attr.directive
    def __tablename__(cls) -> str:
        concept = cls.__project_storage_concept__
        cadence = getattr(cls, "__cadence__", None)
        if cadence:
            concept = f"{concept}_{cadence}"
        return schema_table_name(
            PROJECT_TABLE_APP,
            concept,
            suffix=markets_auto_register_namespace(),
        )


__all__ = [
    "BinanceMarketsMetaTableMixin",
    "BinanceMarketsTimeIndexMetaTableMixin",
    "ProjectStorageNameMixin",
]
