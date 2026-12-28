# Markets integration

Use the Markets remote row backend for registries, holdings, calendars, targets, signal
metadata and published portfolio series. The connector attaches its own tables only. Batch
helpers in `markets_api.py` avoid per-row requests. Checks live in
`tests/test_markets_api_boundary.py`. See [the architecture decision](../adr/0025-binance-connector-backend.md).
