"""Read-only catalog operations for the Binance-registered ms-markets Assets."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from ms_markets_connectors.services import catalog as _shared_catalog

from binance_connectors.provider_identity import VENUE


def serialize_asset(asset) -> dict[str, Any]:
    from binance_connectors.assets.binance_asset_details import binance_details_for_asset_uid

    return _shared_catalog.serialize_asset(
        asset,
        details_for_asset_uid=binance_details_for_asset_uid,
        openfigi_details_for_asset_uid=None,
        venue=VENUE,
    )


def get_asset(asset_uid: str) -> dict[str, Any] | None:
    from binance_connectors.runtime import start_markets_engine

    return _shared_catalog.get_asset(
        asset_uid,
        start_markets_engine=start_markets_engine,
        provider_serialize_asset=serialize_asset,
    )


def list_assets(
    *,
    limit: int = 25,
    offset: int = 0,
    search: str | None = None,
    ordering: str = "ticker",
    category_uid: uuid.UUID | str | None = None,
    uids: Sequence[uuid.UUID | str] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    from binance_connectors.assets.binance_asset_details import (
        BINANCE_IDENTIFIER_PREFIX,
        BinanceAssetDetailsTable,
    )
    from binance_connectors.markets_api import (
        assets_by_uid,
        category_member_asset_uids,
    )
    from binance_connectors.runtime import start_markets_engine

    return _shared_catalog.list_assets(
        limit=limit,
        offset=offset,
        search=search,
        ordering=ordering,
        category_uid=category_uid,
        uids=uids,
        identifier_prefix=BINANCE_IDENTIFIER_PREFIX,
        AssetDetailsTable=BinanceAssetDetailsTable,
        assets_by_uid=assets_by_uid,
        category_member_asset_uids=category_member_asset_uids,
        openfigi_details_by_asset_uid=None,
        start_markets_engine=start_markets_engine,
        venue=VENUE,
    )


__all__ = ["get_asset", "list_assets", "serialize_asset"]
