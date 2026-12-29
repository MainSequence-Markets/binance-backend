# Operations

## Fresh installation

Use empty storage for the connector. ADR 0025 uses the `binance_v2__` table prefix,
a new version table and independent series in the existing `binance-connectors` namespace.
The `binance_connectors__` tables from earlier releases stay outside this provider. Stop superseded schedules and let workers exit
before cutover. Never truncate time-index tables to reset progress. Leave shared Markets
resources, exchange balances, credentials and outstanding exchange orders untouched.

1. Keep the two API families fixed in the workflow. `binance` runs Spot and
   `binance-usdm` runs USD-M Futures. Each set of workers and dispatchers uses the
   corresponding `BINANCE_CONNECTORS_ACCOUNT_FAMILY` and `BINANCE_CONNECTORS_QUOTE=USDT`.
   Both use the same schema and migration Job.
2. A person creates the keyring with `metatables encryption new-keyring` and supplies it as
   `BINANCE_CONNECTORS_DATA_KEY`. Only the two API workloads get Secret read access. Enter
   exchange keys through the managed account form. Use Binance Demo Trading keys with the paper environment. Spot Testnet keys are incompatible.
3. Run `binance-connectors-migrate` as its workload user against new storage. Revision
   `0001` is the only initial revision. Check the owning Team grants and run again to verify
   the current revision. Other Jobs exit successfully without doing work during schema lag.
4. Verify the API, authenticated MCP, requester-bound Agent and matching monitor. Register
   accounts and assets afresh. Have the application publish the initial weights.
5. Check the release criteria in [ADR 0025](../adr/0025-binance-connector-backend.md#release-verification)
   before enabling production operations.

## Register Demo accounts

Create system-generated keys in [Binance Demo Trading](https://demo.binance.com/en/my/settings/api-management).
In the Binance Connectors monitor, choose Spot or USD-M Futures, open Accounts, register
an account and leave Binance Demo selected. Repeat in the other market. USD-M requires
one-way mode, single-asset USDT collateral and permission to read the paired Spot UID.
Do not enter live keys. Registration reads balances and validates the account without placing orders.

From the signed-in Binance backend checkout, an interactive alternative for each market is

```sh
.venv/bin/python scripts/register_demo_account.py spot
.venv/bin/python scripts/register_demo_account.py usdm
```

Check the displayed Main Sequence environment before typing. Both prompts hide input.
The script uses the deployed API only, always sends `environment=paper` and prints only the
new account UID on success. Never put key values in command arguments, files or chat.

## Markets version and ledger checks

Check the Markets API's `ms_markets_version` field on `GET /health` before deploying this
connector. It must meet or exceed the installed library version (6.6.3 in this lock).
The API's own `version` field is separate. When the API is behind, the schema gate skips
the Job with exit code zero. Verify actual portfolio output when testing the rollout.

Fresh ADR 0025 installations start with empty ledgers. If an installation has portfolios
that traded on an earlier library, their stored event revisions are incompatible with
6.6.3. An operator must recompute each affected private ledger once under the
[upstream upgrade procedure](https://github.com/MainSequence-Markets/MainSequenceMarkets/blob/v6.6.3/CHANGELOG.md).
Keep rebalance state and published weights and values. The dependency upgrade makes no
changes to persisted data. Existing misclassified price rows also stay unchanged.

## Workload access and the owning Team

All workloads need MetaTables reader. Markets callers also need ms-markets-backend reader.
The first migration creates the namespace. An Organization admin grants the Environment Team
editor on `binance-connectors` and makes the workload users members. Never grant tables
directly to users or run the migration as admin. The API and dispatchers have runner rights
only for the Jobs they submit. Public prices need no exchange credentials.

## Public daily prices

Both portfolio and bars workers use `BINANCE_UPDATES_SOURCE=vision`. They read monthly
and daily kline files from [Binance public data](https://github.com/binance/binance-public-data).
The price workers need no exchange credentials. A final day can become available after
the scheduled run. Retry the failed update after publication. Missing files must never
be replaced with synthetic prices. Registration, account sync and order actions still
require Binance API availability from the application host.

## Scheduling

The bars dispatcher starts a run for each eligible configuration at 05:00 UTC for
Spot and 13:00 UTC for USD-M. These times allow for delayed daily archive publication.
Its worker, `Binance Bars Update`, uses the workflow key `binance-bars-worker` and runs
`src/jobs/run_binance_bars_update.py`. The old `binance-bars-update` key was bound to
a different, immutable execution path. After replacing a worker, check the deployed
Job's access list for the API and dispatcher workload users. Both need the declared
`runner` binding on the new UID. Verify that all four Jobs use the expected commit
and wait for their images before dispatching. The portfolio
dispatcher sends a single run at 07:00 UTC for Spot and 15:00 UTC for USD-M with repeated `--configuration-uid` arguments.
Unscheduled configurations can run manually if enabled. A portfolio run includes its price
dependencies. Inspect the JobRun and each configuration result.

USD-M portfolios require settled funding marks. The first supported signal time is
2023-10-31 08:00 UTC. Binance returns empty marks in earlier BTC and ETH history.
Invalid marks during the supported period still fail the run. Funding requires
access to the Binance Futures REST API even when candles come from public files.

## Check an isolated release

Use a dedicated active Demo registration in either market and a signed-in
Main Sequence caller who owns it. Match the local family and quote to the deployed settings.
The check writes to the selected release and its Markets environment.

```sh
BINANCE_CONNECTORS_ACCOUNT_FAMILY=spot uv run python scripts/lifecycle_check.py --release-uid SPOT_RELEASE_UUID --account-uid SPOT_DEMO_ACCOUNT_UUID
BINANCE_CONNECTORS_ACCOUNT_FAMILY=usdm uv run python scripts/lifecycle_check.py --release-uid USDM_RELEASE_UUID --account-uid USDM_DEMO_ACCOUNT_UUID
```

The driver resolves the release through the SDK. It checks the family, Demo mode and bars feed, rejects live accounts before writes,
syncs the paper account, plans and registers BTC and ETH against the configured quote,
publishes two dated observations, then creates two unscheduled portfolios with one signal
and separate bars. It polls both JobRuns, checks recorded weights and published values,
retires each portfolio and removes the named rule. It prints a run name, JobRun IDs
and timings. The paper registration, registered assets, snapshots and retired history remain.
A failed run stops at its failing stage. Use its unique run name to inspect remaining resources
and retire them after any outstanding JobRun ends.

The unscheduled `src/jobs/run_lifecycle_check.py` entry point accepts the same arguments
after checking the schema. Neither entry point takes exchange keys, changes targets,
places orders or deletes accounts. Use exchange doubles for order checks and a separate
multi-day check for newly added instruments and settlement.
