"""Validate terms persisted when the instrument was registered, never infer missing terms."""

import hashlib
import json
from decimal import Decimal

from binance_connectors.assets.resolution import binance_details_by_identifier
from binance_connectors.portfolios.exposure import BinancePortfolioExposureMapping
from binance_connectors.settings import QUOTE


def perpetual_terms(identifiers):
    rows = binance_details_by_identifier(identifiers)
    terms = {}
    for identifier in dict.fromkeys(identifiers):
        row = rows.get(identifier) or {}
        data = row.get("raw_payload") or {}
        if isinstance(data, str):
            data = json.loads(data)
        if (
            row.get("asset_class") != "crypto_perp"
            or data.get("contractType") != "PERPETUAL"
            or data.get("marginAsset") != QUOTE
            or data.get("quoteAsset") != QUOTE
            or data.get("symbol") != row["symbol"]
        ):
            raise ValueError("Missing or incompatible Binance perpetual contract.")
        from binance_connectors.venue import quantity_step

        step = quantity_step(data)
        size = Decimal(str(data.get("contractSize", 1)))
        if not step.is_finite() or not size.is_finite() or step <= 0 or size <= 0:
            raise ValueError("Invalid contract size or quantity increment.")
        unit = data["baseAsset"]
        version = hashlib.sha256(
            json.dumps([row["symbol"], unit, QUOTE, str(size), str(step)]).encode()
        ).hexdigest()
        terms[identifier] = BinancePortfolioExposureMapping(
            unit, identifier, row["symbol"], float(size), float(step), unit, QUOTE, version
        )
    return terms
