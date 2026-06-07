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

from msm.base import MarketsMetaTableMixin, MarketsTimeIndexMetaTableMixin

from src.settings import PROJECT_TABLE_APP


class BinanceMarketsMetaTableMixin(MarketsMetaTableMixin):
    """``MarketsMetaTableMixin`` whose physical tables use the project app segment."""

    __abstract__ = True
    __markets_storage_app__: ClassVar[str] = PROJECT_TABLE_APP


class BinanceMarketsTimeIndexMetaTableMixin(MarketsTimeIndexMetaTableMixin):
    """``MarketsTimeIndexMetaTableMixin`` whose physical tables use the project app segment."""

    __abstract__ = True
    __markets_storage_app__: ClassVar[str] = PROJECT_TABLE_APP


__all__ = [
    "BinanceMarketsMetaTableMixin",
    "BinanceMarketsTimeIndexMetaTableMixin",
]
