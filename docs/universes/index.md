# Asset Universes

ADR 0012 adds durable, connector-owned Universe resources without changing `ms-markets` itself.
A user creates and manages one `AssetUniverse`. Its CoinLore market-cap selection recipe is stored
internally as a `UniverseSource`, and the Universe links that record to one owned `AssetCategory`
whose members are Binance base-currency assets such as `BTC__BINANCE` with
`asset_type=currency`. `UniverseSource` is a persistence boundary, not a separate operator
workflow.

Universe creation accepts the complete market-cap recipe, creates or resolves the internal source,
creates an empty internal category named `BINANCE__UNIVERSE__<UNIVERSE_UID>`, and stores the
relational links without calling the provider. Universe Run is dry-run by default; execution must
be explicit.

The Command Center Universe list advertises **Populate assets** as a backend-discovered action.
Its **Execute population** option defaults to enabled. In that mode the action registers missing
base-currency Assets, atomically replaces membership in the Universe's linked `AssetCategory`, and
publishes the same current observations to `BinanceMarketCapTS`. Turning the option off performs the
same provider and catalog planning without changing Assets, category membership, or market-cap
storage. A newly created market-cap Universe therefore correctly reports zero assets until its first executing
Run completes.

## Stablecoins Universe

The API owns one canonical, user-visible `Stablecoins` Universe. Creation of every ordinary Universe ensures it first through an idempotent registration check. API startup remains attach-only, matching the Alpaca connector boundary, so unavailable data operations cannot prevent the health server from starting. Concurrent registration attempts recover the winner instead of failing.

When the Stablecoins Universe does not exist, the backend creates its internal source marker and owned Asset Category, registers every symbol from `src/stablecoins.py` as a canonical currency Asset, and materializes those Assets as category membership. Once membership is non-empty, the registration check preserves it exactly so user changes are not overwritten.

Users maintain this registry from the Stablecoins Universe detail screen. `PATCH /v1/universes/{universe_uid}` accepts `currency_symbols`, normalizes and deduplicates the symbols, registers missing currency Assets first, and then atomically replaces membership. The Universe must retain at least one member. Locking it blocks membership edits. It cannot be removed, populated from CoinLore, or selected as a ranked source for a Derived Universe.

`GET /v1/assets/currencies` reads only this Universe membership. Therefore Futures and portfolio quote-asset pickers expose exactly the stablecoins maintained by the user, not every currency that happened to be registered by another workflow.

## Lock lifecycle

`AssetUniverse.is_locked` is a soft operational lock. New Universes are unlocked
(`is_locked=false`). Locking one stops it from producing new membership and signal state without
deleting its configuration, owned `AssetCategory`, current category membership, or published
history.

| State | Source preview | Universe dry-run or execution | New signal configuration | Signal Job execution |
| --- | --- | --- | --- | --- |
| Universe unlocked and source enabled | Allowed | Allowed | Allowed | Allowed |
| Universe locked and source enabled | Allowed | Rejected | Rejected | Rejected |
| Source disabled | Rejected | Rejected | Rejected | Rejected |

Locking has the following precise behavior:

- both a dry-run and an executing Universe Run are rejected before provider extraction;
- creating a signal configuration for the Universe is rejected;
- an existing market-cap Signal Job fails when it next attempts to plan or calculate from the
  locked Universe;
- the Universe and its source remain queryable, and the Universe asset list remains readable;
- current `AssetCategory` membership is retained; and
- existing market-cap observations, signal observations, portfolio configurations, portfolio
  results, and Job definitions are not deleted.

Locking changes only the Universe lifecycle row. It does not pause, delete, or unschedule a
Main Sequence Job. In particular, a Portfolio Job consumes already-published signal and bars data
and does not rerun the Universe or source Signal Job, so locking the Universe alone is not a
guaranteed portfolio stop. Operators requiring a full operational stop must separately stop the
related Jobs through their own lifecycle controls.

`UniverseSource.enabled` and `AssetUniverse.is_locked` protect different boundaries. Disabling the
source stops the provider-backed selection recipe itself, including direct source preview.
Locking the Universe stops materialization and new signal consumption while still allowing an
enabled source to be previewed. The lock does not mean the row is immutable: metadata can still be
edited, and the Universe can be unlocked or deleted through its explicit lifecycle actions.
Neither operation is deletion, and changing one flag does not implicitly change the other.

## UI and CLI workflow

The Command Center exposes only **Universes**. Its creation form collects the name, Top-N limit,
stablecoin policy, and explicit exclusions in one operation. It never asks the user to create or
select a `UniverseSource` UID.

The lower-level CLI retains source commands for diagnostics and automation:

```bash
binance-connectors universe-source create \
  --name "Top 10 crypto excluding DOGE and XRP" \
  --top-n 10 \
  --exclude-currency-symbol DOGE \
  --exclude-currency-symbol XRP
binance-connectors universe-source preview <SOURCE_UID>
binance-connectors universe create --source-uid <SOURCE_UID>
binance-connectors universe run <UNIVERSE_UID>
binance-connectors universe run <UNIVERSE_UID> --execute
binance-connectors universe lock <UNIVERSE_UID>
binance-connectors universe unlock <UNIVERSE_UID>
```

The execution path fetches CoinLore once, validates and ranks the bounded result, checks the Binance
currency catalog, registers missing currency Assets through the existing registry, replaces category
membership once, and publishes the same prepared observations to `BinanceMarketCapTS`.

The lower-level operational command republishes market cap for an already materialized Universe:

```bash
binance-connectors run-market-cap-datanode --universe-uid <UNIVERSE_UID>
```

It refuses to publish if current category membership differs from the newly planned selection. Run
the canonical Universe execution to reconcile membership first.

`excluded_currency_symbols` is stored as an uppercase, deduplicated, sorted list. Explicit symbols
and the maintained stablecoin set are removed before the final Top-N is selected, so a Top-10
source still targets ten eligible currencies rather than returning fewer members merely because a
high-ranked currency was excluded. Preview and run results report each explicit removal with reason
`excluded_currency_symbol`.

The maintained stablecoin symbols are connector-owned in `src/stablecoins.py`. The
`exclude_stablecoins` switch applies that set; `excluded_currency_symbols` is the operator-owned
supplement for any other currencies. Stablecoin exclusion is enabled by default; pass
`--include-stablecoins` when creating a source to disable it.

## Derived Universes

A `DerivedUniverse` is the explicit bridge from a ranked base-currency Universe to a target
instrument Universe. It owns `target_type`, the Futures quote when applicable, an `AssetCategory`
containing current target membership, and persisted source-to-target mapping rows. Supported targets
are `base_currency` (identity mapping) and `usdm_perpetual`. Its cardinality is derived from the
source Universe; there is no separate target-size policy.

For Futures, planning queries Binance USD-M `/fapi/v1/exchangeInfo` and intersects the source
Universe members with contracts whose `contractType` is `PERPETUAL`, `status` is `TRADING`, and
whose quote and margin assets both match the selected quote Asset. Unsupported source members are
recorded as mapping rejections and are not replaced with lower-ranked currencies outside the source
Universe. Execution registers the verified Futures before materializing their membership. Signals
reference the Derived Universe and are keyed by its target Assets; Portfolios do not translate them.

## Storage contract

`BinanceMarketCapTS` is the project's single daily, provider-neutral market-cap
TimeIndexMetaTable. Its canonical observation fields are:

- `time_index`: UTC nanosecond observation timestamp;
- `asset_identifier`: FK to the registered base-currency Asset; and
- `market_cap`: finite, non-negative current market capitalization in USD.

It stores neither Universe/provider identity nor rank or supply. Two nullable legacy columns,
`price` and `volume`, remain on the existing table for schema compatibility; the canonical CoinLore
publisher leaves them null. No second market-cap TimeIndexMetaTable is registered.

## API resources

The capability API exposes Alpaca-shaped `/v1/universe-sources`, `/v1/universes`, and user-facing
`/v1/derived-universes` resources,
including discovery, source preview, Universe assets, run, lock, unlock, and removal.
Bulk Universe Run accepts `options.execute=true` to mutate; omission is a dry-run.

## Migrations

The `universes` scope owns `UniverseSource`, `AssetUniverse`, `DerivedUniverse`, and
`DerivedUniverseMapping`; `market-cap` resolves the existing
canonical `BinanceMarketCapTS` model.

```bash
binance-connectors migrations revision --local --scope universes,market-cap --name "ADR 0012 universes and observed market cap"
metatables --local migrations upgrade --provider src.migrations:migration
```

These commands author the revision and apply it to the local runtime. Hosted environments receive it
from the deployment workflow's migration Job before the API rolls out. Runtime attachment is
attach-only, so the migration must be applied before starting the API or running Universe commands.
