# ADR 0010: Adopt ms-markets 1.0.13 And The Capability API

Status: Superseded in part by [ADR 0011](0011-consume-ms-markets-http-toolkit.md)

Date: 2026-09-09

## Context

The repository had SDK 4-era updater calls and portfolio configuration fields that no longer exist in
Main Sequence SDK 8.1.8 and `ms-markets` 1.0.13. It also had CLI-only account and asset workflows,
while Alpaca Connectors exposes those capabilities through a consistent FastAPI contract.

The reusable market models and services already exist in `ms-markets`. Duplicating those models or
CRUD services in each connector would create incompatible behavior. The released wheel does not yet
ship the provider-neutral HTTP application helpers present in the `ms-markets` source repository.

## Decision

1. Pin the runtime floor to Main Sequence 8.1.8 and `ms-markets[portfolios]` 1.0.13.
2. Remove obsolete `debug_mode`, `force_update`, and `portfolio_prices_frequency` usage.
3. Build one source bars node and reuse the same instance in both the market-cap and interpolated-price
   branches. A single top-level `PortfoliosDataNode.run(update_tree=True, update_pointers=True)` drives
   the graph.
4. Use `ValuationAlignmentPolicy` and the current no-argument `ImmediateSignal` contract.
5. Expose the Alpaca-compatible core route structure for project state, assets, accounts, and
   holdings.
6. Keep the HTTP layer thin. Delegate canonical rows and persistence to `ms-markets`; keep only
   Binance provider behavior in this repository.
7. Accept account credentials only as Main Sequence Secret references.

## Consequences

The current portfolio path is compatible with the installed SDK and avoids pre-running dependency
nodes. Account, asset, and holdings capabilities now have consistent API and CLI surfaces.

The remaining collection/discovery/error helpers are local pending an upstream installable API extra.
The process-local registration-operation ledger is suitable for one worker only and is explicitly not
claimed as restart-safe. A later upstream release should own that durable provider-neutral mechanism,
after which the local helpers can be removed without changing the public routes.

## Verification

- Static regression tests reject removed updater run keywords in production code.
- API contract tests verify the route structure, discovery envelope, Secret-reference boundary,
  cache headers, and sanitized errors.
- The full offline test suite passes against Main Sequence 8.1.8 and `ms-markets` 1.0.13.
- The live migration chain reports `0005 (head)`: the six core project tables and the active-source
  dynamic interpolation table are finalized, and the complete API runtime model union attaches
  successfully.
