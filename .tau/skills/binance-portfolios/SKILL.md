---
name: binance-portfolios
description: Inspect, run and retire analytical portfolios and manage their rebalance rules.
---

# Portfolios

Read the current schema with `binance__list_tools`. Invoke the named tool through
`binance__call_tool` under the verified requester. Never request or transmit keys in chat.

Use `binance_query_portfolios` for the portfolio, its history and runs. An application owns
the signal inputs and creates portfolios. Do not write weights. Complete observations close
omitted positions. Use `binance_query_rebalance_configurations` to inspect the rule. Use
`binance_manage_rebalance_configuration` for requested rule changes. Immediate and calendar
signals trade at observed prices on CRYPTO_24_7 UTC sessions.

Use `binance_manage_portfolio` for requested changes, runs or retirement. Report JobRun UIDs.
Retirement is blocked while a current account target references the portfolio. A simulation
never authorizes exchange orders. A settled USD-M position can still have open exposure.
