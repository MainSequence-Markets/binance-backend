"""Where the portfolio time series of this connector live (ms-markets ADR 0047).

The connector no longer attaches the ms-markets portfolio tables to its runtime: updaters bind
their output tables themselves, and readers resolve a storage class's ``TimeIndexMetaTable`` by
catalog lookup with :func:`registered_time_index_meta_table`.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "registered_time_index_meta_table",
    "registered_time_index_meta_table_or_none",
]


def registered_time_index_meta_table_or_none(storage: type[Any]) -> Any | None:
    """The registered ``TimeIndexMetaTable`` of ``storage``, or ``None`` when not migrated.

    A bound class (attached or already used by an updater) answers without a catalog call.
    """

    bound = getattr(storage, "get_time_index_meta_table", lambda: None)()
    if bound is not None:
        return bound

    from .interpolated_prices_schema import find_time_index_meta_table_by_physical_name

    meta_table = find_time_index_meta_table_by_physical_name(storage.__table__.name)
    if meta_table is not None:
        bind = getattr(storage, "_bind_meta_table", None)
        if callable(bind):
            bind(meta_table)
    return meta_table


def registered_time_index_meta_table(storage: type[Any]) -> Any:
    """The registered ``TimeIndexMetaTable`` of ``storage``; raises when it is not migrated."""

    meta_table = registered_time_index_meta_table_or_none(storage)
    if meta_table is None:
        raise LookupError(
            f"{storage.__table__.name} is not registered in this Environment's MetaTables "
            "catalog; run the deployment migration Job (locally: metatables --local migrations "
            "upgrade --provider src.migrations:migration)."
        )
    return meta_table
