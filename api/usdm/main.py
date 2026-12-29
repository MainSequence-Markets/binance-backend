"""USD-M entry point for the same account-owned API, with a fixed workload family."""

from binance_connectors.api.app.main import app
from binance_connectors.settings import FAMILY

if FAMILY != "usdm":
    raise RuntimeError("The USD-M API requires BINANCE_CONNECTORS_ACCOUNT_FAMILY=usdm.")

__all__ = ["app"]
