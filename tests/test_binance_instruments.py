import uuid


def binance_catalog_asset(
    symbol: str,
    asset_id: uuid.UUID,
    *,
    exchange: str = "NASDAQ",
    asset_class: str = "crypto",
    **fields,
) -> dict:
    """One asset as Binance's ``GET /v2/assets`` returns it."""
    return {
        "id": str(asset_id),
        "class": asset_class,
        "exchange": exchange,
        "symbol": symbol,
        "name": f"{symbol} Name",
        "status": "active",
        "tradable": True,
        "marginable": True,
        "maintenance_margin_requirement": 30,
        "margin_requirement_long": "30",
        "margin_requirement_short": "100",
        "shortable": True,
        "easy_to_borrow": True,
        "fractionable": True,
        "attributes": [],
        **fields,
    }
