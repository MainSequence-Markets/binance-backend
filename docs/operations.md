# Operations

## Local Environment

The repository is intended to be used through the project virtual environment and the MainSequence CLI.

Typical setup:

```bash
mainsequence project build_local_venv --path .
uv sync
```

## Before Any Live Validation

Run:

```bash
mainsequence project current --debug
mainsequence project refresh_token --path .
```

Those checks confirm the selected project context and refresh the local token before backend operations.

## macOS SSL Notes

The Binance fetch helpers use a shared SSL context builder in `src/http_utils.py`.

On macOS, the code prefers:

- `MAINSEQUENCE_SSL_CA_FILE`
- `SSL_CERT_FILE`
- `REQUESTS_CA_BUNDLE`
- otherwise the local `.venv` `certifi` bundle when available

This exists because Python.org macOS interpreters often fail certificate validation when they are run outside the project virtual environment.

## Focused Registration Scripts

The repository currently includes targeted scripts for one-pair or one-contract checks:

```bash
./.venv/bin/python scripts/register_single_spot_asset.py --top-n 100
./.venv/bin/python scripts/register_single_option.py --symbol BTC-260327-100000-C
./.venv/bin/python scripts/register_single_usdm_future.py --pair BTC/USDT
./.venv/bin/python scripts/register_single_usdm_delivery_future.py --contract BTCUSDT_260626
./.venv/bin/python scripts/register_single_coinm_future.py --contract BTCUSD_PERP
```

For the spot top-market-cap workflow:

```bash
./.venv/bin/python scripts/register_single_spot_asset.py --top-n 100
```

## Validation Rules

- `scripts/register_single_spot_asset.py` executes registration immediately; it does not have a dry-run flag.
- Verify created assets or updates through the MainSequence CLI instead of assuming success.
- Use isolated namespaces first for future DataNode work.
- Keep explicit records of the exact command and outcome when a validation fails.
- For Binance website data pulls, prefer the website API used by the overview page instead of scraping the WAF-challenged HTML directly.
- The market-cap extractor is a library function in `src/extractors/market_cap.py`; it is not exposed as a project script.
- The market-cap extractor persists state through MainSequence `Artifact.upload_file(...)` in the `BinanceConnectors` bucket rather than writing long-lived local CSV files.
- The default artifact name is stable per extraction size, for example `market_cap_top_100.csv`; the extractor deletes the previous artifact with that logical name before uploading the refreshed state.
- `scripts/register_single_spot_asset.py` now builds a plan for the top-N market-cap base assets that have a Binance SPOT `USDT` quote pair.

## Known Gaps

- Shared recurring jobs are not documented yet because `scheduled_jobs.yaml` does not exist.
- Dashboard release operations are not active yet because the repository only contains the scaffold app.
