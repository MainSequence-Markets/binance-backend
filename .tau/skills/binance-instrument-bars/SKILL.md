---
name: binance-instrument-bars
description: Review, update and monitor public Binance daily prices.
---

# Instrument Bars

Read the current schema with `binance__list_tools`. Invoke the named tool through
`binance__call_tool` under the verified requester. Never request or transmit keys in chat.

Read `binance_project_state` for the active profile. Use `binance_query_bar_configurations`
for configurations, resolution, datasets and observations. A feed belongs to an account and
selects registered assets or the latest eligible holdings. A portfolio owns its own prices,
including the historical assets of its signal. Only create or update account feeds through
`binance_manage_bar_configuration`. Review the resolved scope before requesting an update.
Report the JobRun UID and use `binance_get_job_run_status`. Prices use raw daily klines at
midnight UTC. A price update never captures holdings or places orders.
