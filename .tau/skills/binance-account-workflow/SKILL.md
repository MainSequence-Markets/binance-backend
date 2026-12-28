---
name: binance-account-workflow
description: Manage registered accounts, user-entered key requests and holdings snapshots.
---

# Account Workflow

Read the current schema with `binance__list_tools`. Invoke the named tool through
`binance__call_tool` under the verified requester. Never request or transmit keys in chat.

Use `binance_query_accounts` to list registrations, get details and read holdings. Use
`binance_account_key_request` with `start_registration` or `start_rotation` for key entry.
Return the site link. Check `status` with the request UID or `cancel` a pending request at the
person's direction. Only the site receives credentials. Never collect Secret names.

The default paper environment uses Spot Testnet. USD-M demo is unsupported. Distinguish spot
balances from futures collateral and positions. Use `binance_manage_account` for name or active
status updates, refresh and holdings capture. `remove_keys` keeps the owner and all history.
For a separate deletion request run `plan_delete`, explain the blockers and affected resources,
and require explicit `DELETE <account_uid>` confirmation before `delete`. Never trade.
