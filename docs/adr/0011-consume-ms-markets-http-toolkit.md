# ADR 0011: Consume The ms-markets HTTP Toolkit

Superseded by [connector ADR 0036](https://github.com/MainSequence-Markets/ms-markets-connectors/blob/main/docs/adrs/0036_ms_markets_connectors.md). Generic types now come from `mainsequence_command_center`. Account sync lives in `ms_markets_connectors.contracts.account_sync`.

Date: 2026-09-09

## Context

ADR 0010 introduced an Alpaca-compatible Binance capability API, but `ms-markets` 1.0.13 did not
ship its provider-neutral HTTP machinery. Binance therefore temporarily owned collection,
discovery, bulk-action, error, and observable-operation implementations that belonged in the shared
package.

`ms-markets` 1.0.14 now publishes those contracts and helpers as `msm.api.http`.

## Decision

1. Raise the runtime floor to `ms-markets[portfolios]` 1.0.14.
2. Import resource collections, discovery models, bulk-action contracts, error mapping, and
   observable-operation state from `msm.api.http`.
3. Retain only Binance resource declarations and provider execution callbacks in this repository.
4. Preserve the existing Binance routes and provider-specific response names as thin subclasses of
   the shared contracts.
5. Use the shared owner-scoped in-memory operation store for the current single-worker API while
   explicitly excluding restart safety and multi-worker durability from the claim.

## Consequences

Binance and Alpaca connectors can now share one installable HTTP contract implementation. Fixes to
pagination, discovery validation, sanitized errors, bulk-action structure, or operation lifecycle can
be released once in `ms-markets` instead of copied between provider repositories.

Provider identity, Secret resolution, Binance registration, account refresh, and holdings capture
remain local because they encode Binance behavior rather than generic market-resource mechanics.

## Verification

- Dependency tests require the installed `ms-markets` version to be 1.0.14.
- API tests assert that Binance response types subclass the shared contracts, that the error mapper
  is the shared implementation, and that operation state uses the shared store.
- The full offline suite verifies the unchanged route structure, discovery envelope, credential
  boundary, owner-scoped operation polling, and sanitized dependency errors.
