"""Project-owned MetaTable models managed by the SDK Alembic migration provider.

Mirrors the ms-markets ``migrations/registry.py`` pattern: collect the project's MetaTable models and
let the SDK ``build_metatable_model_registry`` helper keep only the SDK-managed MetaTable contracts and
dedupe them. The resulting tuple is what ``migrations:migration`` registers.
"""

from __future__ import annotations

from mainsequence.meta_tables.migrations import build_metatable_model_registry
from msm.base import MarketsBase


def _metatable_provider_model_sources() -> list[type[MarketsBase]]:
    """The project-owned MetaTable models the SDK Alembic provider manages."""

    from src.account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )
    from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
    from src.data_nodes.binance_bars_storage import binance_bars_storage_models
    from src.portfolios.market_cap_series import BinanceMarketCapStorage

    return [
        *binance_bars_storage_models(),
        BinanceAssetCharacteristicsTable,
        BinanceSpotAccountDetails,
        BinanceFuturesAccountDetail,
        BinanceMarketCapStorage,
    ]


METATABLE_PROVIDER_MODELS: tuple[type[MarketsBase], ...] = tuple(
    build_metatable_model_registry(
        _metatable_provider_model_sources(),
        base=MarketsBase,
    )
)
"""Project-owned MetaTable models managed by the SDK Alembic provider."""


def metatable_provider_models() -> list[type[MarketsBase]]:
    """Return the project-owned MetaTable provider model scope."""

    return list(METATABLE_PROVIDER_MODELS)


__all__ = [
    "METATABLE_PROVIDER_MODELS",
    "metatable_provider_models",
]
