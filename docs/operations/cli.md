# CLI reference

Install with `uv sync --locked` and inspect `uv run binance-connectors --help`. The installed
command has `asset`, `market-data`, `account`, `holdings` and `portfolio` groups. Inspect each
with `--help`. Rebalance rule commands live under `portfolio rebalance`.

Application APIs own signal publication and portfolio creation. Orders are available only
through explicit authenticated execution routes. The CLI has no adoption command. Use the
interactive credential prompt for account registration. Never pass keys as command arguments.
