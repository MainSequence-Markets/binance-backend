"""Resolve the Binance bars table used as the portfolio valuation source.

The current ms-markets portfolio contract takes an explicit valuation DataNode instance. The portfolio
builder uses this UID to attach the registered Binance trade-time bars table, derive the dynamic
``InterpolatedPrices`` output storage, and construct that interpolation node before handing it to
``PortfolioBuildConfiguration.valuation_source_instance``.
"""

from __future__ import annotations

from .config import DEFAULT_PORTFOLIO_FREQUENCY_ID


def resolve_bars_table_uid(frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID) -> str:
    """Return the registered MetaTable uid of the trade-time bar storage for ``frequency_id``.

    Requires the bar storage MetaTable to be attached/registered in the active runtime (auth + the
    markets runtime), exactly like running the bar DataNode. Uses the storage class' own accessor
    (``get_meta_table_uid``) from ``MarketsTimeIndexMetaTableMixin``.
    """

    from ..data_nodes.binance_bars_storage import trade_time_bars_storage

    storage_cls = trade_time_bars_storage(frequency_id)
    uid = storage_cls.get_meta_table_uid()
    if not uid:
        raise RuntimeError(
            f"Bar storage for frequency {frequency_id!r} is not registered/attached yet. "
            "Run the bars DataNode for the category first "
            "(`run-bars-datanode ohlc --asset-category … --frequency-id …`)."
        )
    return str(uid)


__all__ = ["resolve_bars_table_uid"]
