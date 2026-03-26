# DataNodes

The production Binance DataNodes are not implemented yet in this repository.

Current status:

- `src/data_nodes/nodes.py` still contains the project scaffold.
- No Binance market-data storage node has been wired to the new SPOT asset registration code yet.

Operational guidance for future node work:

- Test first in a test namespace.
- Use a smaller time range before any full update or backfill.
- Refresh the project token before validation with `mainsequence project refresh_token`.
- Verify created storage objects and updates through the MainSequence CLI before running large jobs.
