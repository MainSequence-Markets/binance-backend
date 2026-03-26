# Operations

## Local Environment

The local environment was prepared with the MainSequence CLI:

```bash
mainsequence project build_local_venv --path .
uv sync
```

## Before Validation

Before any backend validation or registration run:

```bash
mainsequence project refresh_token
```

Then verify the relevant platform objects through the CLI:

- assets
- data nodes
- updates
- jobs
- dashboards
- portfolios

## Binance SPOT Registration

The registration code has been executed successfully for the focused `BTC/USDT` test case.

For a single-pair test, use:

```bash
./.venv/bin/python scripts/register_single_spot_asset.py --pair BTC/USDT
```

To actually register it later, opt in explicitly:

```bash
./.venv/bin/python scripts/register_single_spot_asset.py --pair BTC/USDT --execute
```

Recommended first run:

1. Refresh the token.
2. Build the registration plan from Binance `exchangeInfo`.
3. Run the registration in a test namespace first when expanding beyond the current `BTC/USDT` check.
4. Verify the created `Asset` objects in MainSequence before any larger rollout.

## Binance Options Registration

For a single-contract preview, use:

```bash
./.venv/bin/python scripts/register_single_option.py --symbol BTC-260327-100000-C
```

## Binance USDM Futures Registration

For a single-contract preview, use:

```bash
./.venv/bin/python scripts/register_single_usdm_future.py --pair BTC/USDT
```

To actually register it later, opt in explicitly:

```bash
./.venv/bin/python scripts/register_single_usdm_future.py --pair BTC/USDT --execute
```

The USDM futures payload builder uses MainSequence `MARKETS_CONSTANTS`, so load the project token environment before generating payloads or running the script in execute mode.

## Binance USD-M Delivery Futures

For a single-contract preview, use:

```bash
./.venv/bin/python scripts/register_single_usdm_delivery_future.py --contract BTCUSDT_260626
```

## Binance COIN-M Futures

For a single-contract preview, use:

```bash
./.venv/bin/python scripts/register_single_coinm_future.py --contract BTCUSD_PERP
```
