# Operations

## Fresh installation

Use empty storage for the connector. ADR 0025 uses the `binance_v2__` table prefix,
a new version table and independent series in the existing `binance-connectors` namespace.
The `binance_connectors__` tables from earlier releases stay outside this provider. Stop superseded schedules and let workers exit
before cutover. Never truncate time-index tables to reset progress. Leave shared Markets
resources, exchange balances, credentials and outstanding exchange orders untouched.

1. Choose one immutable account family and quote for the environment. The workflow declares
   `BINANCE_CONNECTORS_ACCOUNT_FAMILY=spot` and `BINANCE_CONNECTORS_QUOTE=USDT`. USD-M uses
   `usdm`. Apply the same values to all workloads. Do not mix existing tables or progress
   between installations.
2. A person creates the keyring with `metatables encryption new-keyring` and supplies it as
   `BINANCE_CONNECTORS_DATA_KEY`. Only the API workload gets Secret read access. Enter
   exchange keys through the managed account form. Use Binance Demo Trading keys with the paper environment. Spot Testnet keys are incompatible.
3. Run `binance-connectors-migrate` as its workload user against new storage. Revision
   `0001` is the only initial revision. Check the owning Team grants and run again to verify
   the current revision. Other Jobs exit successfully without doing work during schema lag.
4. Verify the API, authenticated MCP, requester-bound Agent and matching monitor. Register
   accounts and assets afresh. Have the application publish the initial weights.
5. Check the release criteria in [ADR 0025](../adr/0025-binance-connector-backend.md#release-verification)
   before enabling production operations.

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

## Scheduling

The bars dispatcher starts a run for each eligible configuration at 00:00 UTC.
Its worker, `Binance Bars Update`, uses the workflow key `binance-bars-worker` and runs
`src/jobs/run_binance_bars_update.py`. The old `binance-bars-update` key was bound to
a different, immutable execution path. After replacing a worker, check the deployed
Job's access list for the API and dispatcher workload users. Both need the declared
`runner` binding on the new UID. Verify that all four Jobs use the expected commit
and wait for their images before dispatching. The portfolio
dispatcher sends a single run at 02:00 UTC with repeated `--configuration-uid` arguments.
Unscheduled configurations can run manually if enabled. A portfolio run includes its price
dependencies. Inspect the JobRun and each configuration result.

## Check an isolated release

Use an isolated Spot installation, a dedicated active paper registration, and a signed-in
Main Sequence caller who owns it. Match the local family and quote to the deployed settings.
The check writes to the selected release and its Markets environment.

```sh
uv run python scripts/lifecycle_check.py --release-uid RELEASE_UUID --account-uid PAPER_ACCOUNT_UUID
```

The driver resolves the release through the SDK. It rejects live accounts before writes,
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
