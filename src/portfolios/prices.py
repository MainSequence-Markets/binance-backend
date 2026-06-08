"""Resolve the price source the ms-markets portfolio engine reads (ADR 0008 §2).

``PricesConfiguration.source_time_index_meta_table_uid`` must be the registered MetaTable uid of a
price table the engine can interpolate (``msm_portfolios`` wraps it with
``APIDataNode.build_from_table_uid``). We point it at our Binance bar storage, which keys on the
ms-markets ``asset_identifier`` dimension (ADR 0005 / ``binance_bars_storage.py``) — so the portfolio
engine reads it directly, no bridge/re-key needed.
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
