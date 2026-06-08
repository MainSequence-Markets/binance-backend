# Binance Connectors

This repository is a MainSequence project for modeling Binance market identities, registering Binance assets, and building Binance market-data DataNodes against the current MainSequence SDK.

## What Exists Today

- Binance spot venue currencies and spot pairs
- Binance options venue currencies and option contracts
- Binance USD-M perpetual futures
- Binance USD-M delivery futures
- Binance COIN-M perpetual and delivery futures
- A shared top-N asset registration script for spot and USD-M perpetual workflows
- Top-N MainSequence asset categories for the registered spot and USD-M perpetual universes
- A Binance bar DataNode module for spot pairs and USD-M perpetuals
- Binance account registration with holdings snapshots
- Market-cap portfolios built from asset categories (ms-markets portfolio engine)
- A command-line interface for all of the above (see CLI Reference)
- A minimal dashboard scaffold

## What Does Not Exist Yet

- A live-validated DataNode run in this repository
- Options, USD-M delivery, and COIN-M DataNodes
- Shared scheduled jobs in `scheduled_jobs.yaml`
- Binance-specific dashboards beyond the scaffold app
- A verified SDK-native instrument layer for crypto spot, options, or futures

## Documentation Guide

- [Agents](agents.md)
- [Project Structure](project_structure.md)
- [Settings](settings.md)
- [Asset Registration](asset_registration.md)
- [CLI Reference](cli.md)
- [Markets](markets.md)
- [Instruments](instruments.md)
- [DataNodes](data_nodes.md)
- [Architecture Decisions](adr/index.md)
- [Dashboards](dashboards.md)
- [Operations](operations.md)

## Current Working Model

The repository keeps Binance asset identity explicit and venue-scoped.

Examples:

- `BTC__BINANCE`
- `BTC/USDT__BINANCE`
- `BTC__BINANCE_OPTIONS`
- `BTC/USDT_260327_100000_C__BINANCE_OPTIONS`
- `BTC__BINANCE_FUTURES`
- `BTC/USDT__BINANCE_FUTURES`
- `BTC/USD__BINANCE_COIN_FUTURES`

Pricing metadata is connector-owned and kept specific to the Binance asset family being registered.

See [Asset Registration](asset_registration.md) for the exact registration workflow and the asset metadata that is persisted in MainSequence.
