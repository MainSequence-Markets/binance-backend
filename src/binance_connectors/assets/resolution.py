"""Shared ms-markets asset resolution helpers.

In the storage-first ms-markets model, ``Asset`` carries only ``uid`` / ``unique_identifier`` /
``asset_type``. Binance's immutable UUID and current symbol live on the required project detail row;
FIGI metadata lives on a separate optional detail row. These helpers are reused by bars, holdings,
portfolios, and API catalog search.

Markets rows (``Asset``, ``AssetCategory`` memberships, ``OpenFigiDetails``) are read with batched
``msm.api`` row calls, which run on the Markets API under the remote backend (ms-markets ADR
0047); this project's details table is read with one compiled statement on its own runtime, and no
statement joins a Markets table.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ms_markets_connectors.services import asset_resolution as _shared_asset_resolution

from binance_connectors.provider_identity import VENUE
from binance_connectors.settings import INSTRUMENT_CLASS


def get_asset_by_unique_identifier(unique_identifier: str) -> Any | None:
    """Return the typed ``Asset`` row for a unique identifier, or ``None``."""
    from msm.api.assets import Asset

    return Asset.get_by_unique_identifier(unique_identifier)


def assets_by_uids(asset_uids: Sequence[Any]) -> dict[str, Any]:
    """Load an Asset UID set with batched Markets reads."""
    from binance_connectors.markets_api import assets_by_uid

    return assets_by_uid(asset_uids)


def assets_by_unique_identifiers(unique_identifiers: Sequence[str]) -> dict[str, Any]:
    """Load an Asset identifier set with batched Markets reads."""
    from binance_connectors.markets_api import assets_by_identifier

    return assets_by_identifier(unique_identifiers)


def _binance_details_rows(where: Any) -> list[dict[str, Any]]:
    """Rows of this project's ``BinanceAssetDetailsTable`` matching ``where`` (one query)."""
    from msm.api.base import operation_result_rows
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    from binance_connectors.assets.binance_asset_details import BinanceAssetDetailsTable
    from binance_connectors.runtime import start_markets_engine

    runtime = start_markets_engine()
    statement = select(
        BinanceAssetDetailsTable.asset_uid,
        BinanceAssetDetailsTable.binance_asset_id,
        BinanceAssetDetailsTable.symbol,
        BinanceAssetDetailsTable.name,
    ).where(where, BinanceAssetDetailsTable.asset_class == INSTRUMENT_CLASS)
    operation = compile_markets_statement(statement, context=runtime.context, operation="select")
    return operation_result_rows(execute_markets_operation(operation, context=runtime.context))


def binance_details_by_identifier(unique_identifiers: Sequence[str]) -> dict[str, dict[str, Any]]:
    from binance_connectors.assets.binance_asset_details import (
        BinanceAssetDetailsTable,
        build_binance_unique_identifier,
        parse_binance_unique_identifier,
    )
    from binance_connectors.runtime import start_markets_engine

    return _shared_asset_resolution.details_by_identifier(
        unique_identifiers,
        AssetDetailsTable=BinanceAssetDetailsTable,
        build_unique_identifier=build_binance_unique_identifier,
        parse_unique_identifier=parse_binance_unique_identifier,
        start_markets_engine=start_markets_engine,
        include_raw=True,
        venue=VENUE,
    )


def openfigi_details_for_asset_uid(asset_uid: Any) -> Any | None:
    """Return the ``OpenFigiDetails`` row for an asset uid, or ``None``."""
    from msm.api.assets import OpenFigiDetails

    rows = OpenFigiDetails.filter(asset_uid=str(asset_uid), limit=1)
    return rows[0] if rows else None


def ticker_and_optional_figi(unique_identifier: str) -> tuple[str | None, str | None]:
    """Resolve the Binance symbol and optional FIGI for a canonical asset identifier."""
    return ticker_and_optional_figi_by_unique_identifiers([unique_identifier]).get(
        unique_identifier,
        (None, None),
    )


def ticker_and_optional_figi_by_unique_identifiers(
    unique_identifiers: Sequence[str],
) -> dict[str, tuple[str | None, str | None]]:
    from binance_connectors.assets.binance_asset_details import BinanceAssetDetailsTable
    from binance_connectors.markets_api import (
        assets_by_identifier,
    )

    return _shared_asset_resolution.ticker_and_optional_figi_by_unique_identifiers(
        unique_identifiers,
        AssetDetailsTable=BinanceAssetDetailsTable,
        assets_by_identifier=assets_by_identifier,
        openfigi_details_by_asset_uid=None,
        details_rows=_binance_details_rows,
    )


def assets_for_ticker(ticker: str) -> list[Any]:
    from binance_connectors.assets.binance_asset_details import BinanceAssetDetailsTable
    from binance_connectors.markets_api import assets_by_uid

    return _shared_asset_resolution.assets_for_ticker(
        ticker,
        AssetDetailsTable=BinanceAssetDetailsTable,
        assets_by_uid=assets_by_uid,
        details_rows=_binance_details_rows,
    )


def unique_identifiers_for_ticker(ticker: str) -> list[str]:
    return _shared_asset_resolution.unique_identifiers_for_ticker(
        ticker, provider_assets_for_ticker=assets_for_ticker
    )


__all__ = [
    "binance_details_by_identifier",
    "assets_by_uids",
    "assets_by_unique_identifiers",
    "assets_for_ticker",
    "get_asset_by_unique_identifier",
    "openfigi_details_for_asset_uid",
    "ticker_and_optional_figi",
    "ticker_and_optional_figi_by_unique_identifiers",
    "unique_identifiers_for_ticker",
]
