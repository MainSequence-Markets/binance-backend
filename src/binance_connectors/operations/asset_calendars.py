"""Link this project's Binance assets that have no trading calendar to their class's one (ADR 0026).

ms-markets 4.0.0 computes an asset's price bars from the stored calendar it is linked to and
refuses a price update for an asset with no link; its revision 0028 creates the links empty.
Registration links every asset it writes. This admin operation links the Binance assets
registered before, once per Environment: of every asset this project's details table describes,
only those Markets lists as having no trading calendar are linked, on the calendar of their
Binance class. An asset that has a calendar is not written, and ``relink=False`` keeps one that
was linked between the read and the write.
"""

from __future__ import annotations

from typing import Any

from ms_markets_connectors.operations import asset_calendars as _shared_asset_calendars

from binance_connectors.provider_identity import VENUE


def _binance_identifiers_by_calendar() -> dict[str, list[str]]:
    from binance_connectors.assets.binance_asset_details import (
        BinanceAssetDetailsTable,
        build_binance_unique_identifier,
        trading_calendar_from_binance_class,
    )
    from binance_connectors.runtime import start_markets_engine

    return _shared_asset_calendars.identifiers_by_calendar(
        AssetDetailsTable=BinanceAssetDetailsTable,
        build_unique_identifier=build_binance_unique_identifier,
        trading_calendar_from_class=trading_calendar_from_binance_class,
        start_markets_engine=start_markets_engine,
        venue=VENUE,
    )


def _unlinked_identifiers() -> set[str]:
    return _shared_asset_calendars._unlinked_identifiers()


def link_binance_asset_calendars(*, execute: bool = False) -> dict[str, Any]:
    from binance_connectors.assets.calendars import ensure_trading_calendars_stored

    return _shared_asset_calendars.link_asset_calendars(
        execute=execute,
        ensure_trading_calendars_stored=ensure_trading_calendars_stored,
        load_calendars=_binance_identifiers_by_calendar,
        unlinked_identifiers=_unlinked_identifiers,
    )


__all__ = ["link_binance_asset_calendars"]
