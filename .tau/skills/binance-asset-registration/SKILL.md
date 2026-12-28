---
name: binance-asset-registration
description: Inspect and register Binance instruments by exact symbol.
---

# Asset Registration

Read the current schema with `binance__list_tools`. Invoke the named tool through
`binance__call_tool` under the verified requester. Never request or transmit keys in chat.

Find the account with `binance_query_accounts` and existing records with `binance_query_assets`.
Call `binance_register_assets` with `plan`, the account UID and symbols such as `BTCUSDT`.
Explain every missing instrument and reference-only warning. Use `execute` only for an approved
plan. A bare currency does not identify a trading pair. The connector derives a stable ID from
the product and symbol. An asset registration alone provides no execution authority.
