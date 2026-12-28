"""Main Sequence FastAPI resource entry point.

The deployed resource is discovered at this path, so it stays here while the application lives in
the installed `binance_connectors.api` package. This file is not part of the wheel.

`binance_connectors.api.app.main.create_app()` built this application and installed the SDK request
identity that the platform's FastAPI launcher requires before it serves the app.
"""

from binance_connectors.api.app.main import app

__all__ = ["app"]
