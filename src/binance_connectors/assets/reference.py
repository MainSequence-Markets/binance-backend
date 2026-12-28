"""Catalog-only instruments. Qualified symbols keep ambiguous venues separate."""

from __future__ import annotations

from binance_connectors.venue import _get, instrument_id

_ENDPOINTS = {
    "COINM": "https://dapi.binance.com/dapi/v1/exchangeInfo",
    "USDM_DELIVERY": "https://fapi.binance.com/fapi/v1/exchangeInfo",
    "INDEX": "https://fapi.binance.com/fapi/v1/exchangeInfo",
    "OPTION": "https://eapi.binance.com/eapi/v1/exchangeInfo",
    "SPOT_PAIR": "https://api.binance.com/api/v3/exchangeInfo",
}
REFERENCE_TYPES = {
    "coinm": "future",
    "usdm_delivery": "future",
    "option": "option",
    "index": "index",
    "spot_pair": "currency_spot",
}


def reference_instruments(symbols, *, timeout):
    from .binance_instruments import BinanceAssetRecord

    documents = {}
    matches = {}
    for requested in symbols:
        family, sep, symbol = requested.partition(":")
        if not sep or family not in _ENDPOINTS or not symbol:
            continue
        endpoint = _ENDPOINTS[family]
        if endpoint not in documents:
            documents[endpoint] = _get("GET", endpoint, {}, {}, timeout)
        document = documents[endpoint]
        rows = document.get("optionSymbols" if family == "OPTION" else "symbols", [])
        if family == "INDEX":
            # Use only an underlying confirmed by a USD-M perpetual contract.
            contract = next(
                (
                    r
                    for r in rows
                    if r.get("pair") == symbol and r.get("contractType") == "PERPETUAL"
                ),
                None,
            )
            if not contract:
                continue
            row = {k: contract[k] for k in ("pair", "baseAsset", "quoteAsset", "status")}
        else:
            row = next((r for r in rows if r.get("symbol") == symbol), None)
            if not row:
                continue
            if family == "USDM_DELIVERY" and row.get("contractType") not in {
                "CURRENT_QUARTER",
                "NEXT_QUARTER",
            }:
                continue
        matches[requested] = BinanceAssetRecord(
            binance_asset_id=instrument_id(symbol, family.lower()),
            symbol=requested,
            name=symbol,
            exchange="BINANCE",
            asset_class=family.lower(),
            status=row.get("status") or row.get("contractStatus") or "LISTED",
            tradable=False,
            raw_payload=row,
            attributes=["reference_only"],
        )
    return matches
