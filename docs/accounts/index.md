# Accounts and holdings

Register with a verified owner. A rotation must resolve to the original account in the same
environment and market. Spot captures free and locked quantities and prices direct currency
pairs in the configured quote. USD-M verifies a paired spot UID and captures wallet collateral
and one-way open positions separately. Untestable identities and unsupported exposures fail.

Sync captures holdings, reads the target, sizes signed units at the configured increments
and allocates through Markets. With no target it stops after capture. A pending first
rebalance can defer allocation. Capture survives later failure. Removing keys retains
ownership and history. See [the API guide](../api.md) for full deletion.
