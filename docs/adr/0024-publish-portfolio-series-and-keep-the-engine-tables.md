# ADR 0024: Publish Portfolio Series And Keep The Engine's Tables

Status: Accepted. It replaces the core-table cutover (`portfolio move-series`) and the Markets
portfolio catalog registrations, the dynamic `InterpolatedPrices` provider of
[ADR 0016](0016-deployment-migration-job.md) (decisions 2 and 4), and the separate spot accounting
path of [ADR 0014](0014-binance-perpetual-funding-portfolio-accounting.md). Its revision is a
one-time exception to rule 5 of
[ADR 0020](0020-workload-access-and-table-owning-team.md) (add first, drop in a later release).

Date: 2026-12-28

## Context

The Markets API moved to its own platform repository, `ms-markets-backend`, on 2026-12-20, and the
`ms-markets` package became a library (ms-markets ADR 0069). Releases before 6.6.0 look the API up
under the old repository name, so this connector, on 3.4.0, could no longer find it. The migration
Job also failed: the 0.1.63 MetaTables client expects one `namespace` on a catalog row, and the
MetaTables API now answers with a list of `namespaces`, so the client refused its own version
table's registration and the rollout stopped.

Three major ms-markets releases lie between 3.4.0 and 6.6. What they change here:

- A producer publishes its series to Markets, which reads only its own tables. The portfolio
  catalog, its registrations and the shared history moves are gone (ms-markets ADR 0060).
- Every portfolio keeps a ledger. Its weights and values are projections of the ledger, a weight is
  position value over NAV, and the engine without a ledger is gone (ms-markets ADR 0065).
- An Asset trades at its next *observed* price, inside an open session of its trading calendar
  (ms-markets ADR 0055, 0056 and 0058). A calendar is session rules and exceptions, not one row per
  date, and prices are not interpolated for an Asset without one.
- An application declares its tables with class statements on its own declarative base
  (ms-markets ADR 0066). The factories that built them from configuration are gone.

## Decision

1. **Versions.** Require `mainsequence>=9.0.54`, `mainsequence-metatable>=0.1.96` and
   `ms-markets[portfolios]>=6.6.1`, and declare `pip>=26.2.2`, which ms-markets no longer brings.
   `uv.lock` holds the ms-markets release the Environment's Markets API runs. The schema gate reads
   that release from `ms_markets_version` on `/health`; `version` there is the API's own.
2. **One base, one provider.** Every table of this application is declared on
   `src.base.ProjectBase`, whose metadata holds no Markets table. `src.migrations:migration` is the
   only provider the migration Job applies.
3. **What is published and what is private.**

   | Series | Where it lives |
   |---|---|
   | Signal weights | this connector's table, and published to Markets by the signal's own run |
   | Portfolio weights and values | published to Markets by the portfolio's run; no table here |
   | Rebalance state, calendar events, event ledger, interpolated prices, USD-M marks | this connector's tables; Markets never reads them |

   Markets needs no access to this connector's tables.
4. **Interpolated prices are an ordinary table.** ms-markets keys it by the bars table's physical
   name, cadence and rule, which are the same in every Environment. One committed revision creates
   it, so `prepare-interpolated-prices` and the per-Environment revisions are gone. The table is
   keyed by Binance instrument; `BinanceHeldAssetPrices` answers a read of a held currency with the
   price of its pair, and values the quote Asset at 1.
5. **One engine.** Spot and USD-M portfolios both run through ms-markets' `run_portfolio`. They
   differ in valuation, lifecycle events and execution terms only
   (`src/portfolios/execution.py`). The ledger opens in cash at the last UTC midnight strictly
   before the signal's first observation, because the first rebalance is sized with the last price
   before it.
6. **A portfolio's run reads its signal and never computes it.** The signal Job plans the Universe
   and ingests the market caps of one observation, which a portfolio's run cannot do. The exposure
   signal of a USD-M portfolio over a plain Universe is computed in the run, from the stored signal.
7. **Trading calendar.** `CRYPTO_24_7` is written once from its rules, and registration links every
   spot pair and Future to it. A portfolio's run links the instruments it prices, which covers those
   registered before this release. An existing link is never changed.
8. **Revision 0023 drops what the earlier engine wrote.** It drops the values, weights, rebalance
   state, calendar event and event ledger tables of revision 0019, the interpolated prices of
   revision 0020 and the marks of revision 0013, and creates the tables the engine writes now under
   new names. Rows cannot be deleted and computed again in place: MetaTables keeps a table's
   progress when a migration deletes its rows, and a run would skip them. No portfolio is in use
   yet, so the drop ships in the same release as the code. The signal weights are kept: nothing can
   compute those observations again.

## Consequences

- Between the migration and the rollout the previous API is still serving, and its USD-M accounting
  route reads a table that no longer exists. Runs of the previous release fail in that window
  instead of writing. Downgrading 0023 restores the tables empty.
- The next run of each portfolio computes its history again, from its signal's first observation,
  under the same `Portfolio` identifier. Markets never restates a published row: values and weights
  it already holds for a portfolio stay, and only later ones are added.
- A signal's run publishes the observations it computes from now on. The earlier ones stay in this
  connector's table, where portfolios read them, until a person publishes them
  ([Operations](../operations/index.md#ms-markets-6-upgrade)).
- A variation-margined Future has no value of its own, since its gains are settled in cash, so its
  published weight is 0. Exposure is in the event ledger.
- Portfolio values start at 1.0, whatever the initial NAV.
- The schema gate holds every Job, but not the API, until the Markets API runs the locked release.

### Known limits in ms-markets 6.6.1

Both were reproduced with ms-markets alone, and need a release of ms-markets:

- **After its first run a portfolio over daily bars does not rebalance.** From the second run on,
  interpolation marks every new bar as carried forward, because the last stored row has no trade
  count, and the engine trades only at observed prices. Values are still published. A USD-M
  portfolio also stops settling variation margin. Rows stored with the wrong mark stay wrong until
  they are written again.
- **A portfolio whose signal takes in a new Asset stops at the next run.** The ledger cites every
  Asset it read a price for, and every Asset's execution terms, in past events; a new Asset
  changes them, and the ledger refuses the change.

## Verification

On 2026-12-28, with the locked releases:

- Local MetaTables 0.1.95 and 0.1.96 runtimes on SQLite: a database at revision 0022 upgrades to 0023, and an
  empty one to 0023; a second run reports `already current`. 0023 downgrades to the exact schema of
  0022, upgrades again, and leaves nothing to autogenerate.
- The portfolio Jobs ran end to end against local MetaTables and Markets APIs, with stand-ins for
  Binance and CoinLore, and an independent calculation of the NAV from the fills, prices, fees and
  funding. With the first limit above corrected in a scratch copy of ms-markets, a week of spot and
  USD-M runs and the category builder matched it to 1e-12, and repeated runs wrote nothing. On the
  unmodified release the first runs match and later ones show the limit.
- The same revisions on TimescaleDB 2.10 (PostgreSQL 14), with Alembic: with the dropped tables turned
  into hypertables, 0022 upgrades to 0023 and to the same schema as an empty database, downgrades to
  the exact schema of 0022, and leaves nothing to autogenerate.
- Production's Markets API reported `ms_markets_version` 6.6.1.
- Not verified: the hosted migration Job and rollout.
