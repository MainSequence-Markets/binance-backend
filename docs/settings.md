# Settings

## Purpose

The project keeps shared Binance connector constants in `src/settings.py`.

This module exists to avoid repeating the same venue names, URL endpoints, suffixes, and QuantLib alias maps across multiple asset builders.

## What Lives There

- Binance spot, options, USD-M futures, and COIN-M futures `exchangeInfo` URLs
- venue names and market-type labels
- unique-identifier suffixes
- contract-type constants
- default local security-type labels used by the custom asset payloads
- QuantLib alias maps used when a Binance symbol does not have a direct QuantLib currency class

## QuantLib Alias Policy

The alias maps only affect the QuantLib metadata layer.

They do not change:

- the Binance symbol
- the MainSequence `unique_identifier`
- the venue-specific asset identity

The current settings preserve an existing behavior difference:

- spot assets proxy selected stablecoins such as `USDT` to `USD`
- futures assets additionally proxy `USDC` to `USD`

That difference is preserved intentionally so the refactor does not change payload behavior.
