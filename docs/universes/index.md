# Market-Cap Universes

ADR 0012 adds durable, connector-owned Universe resources without changing `ms-markets` itself.
A `UniverseSource` stores a CoinLore market-cap selection recipe. An `AssetUniverse` links that
source to one owned `AssetCategory`, whose members are Binance base-currency assets such as
`BTC__BINANCE` with `asset_type=currency`.

Universe creation is deterministic and performs no provider call. It creates an empty internal
category named `BINANCE__UNIVERSE__<UNIVERSE_UID>` and the relational link. Preview is read-only.
Universe Run is dry-run by default; execution must be explicit.

## CLI workflow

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

The capability API exposes Alpaca-shaped `/v1/universe-sources` and `/v1/universes` resources,
including discovery, source preview, Universe assets, run, activation, deactivation, and removal.
Bulk Universe Run accepts `options.execute=true` to mutate; omission is a dry-run.

## Migrations

The `universes` scope owns `UniverseSource` and `AssetUniverse`; `market-cap` resolves the existing
canonical `BinanceMarketCapTS` model.

```bash
binance-connectors migrations revision --scope universes,market-cap --name "ADR 0012 universes and observed market cap"
mainsequence migrations upgrade --provider src.migrations:migration head
```

Runtime attachment is attach-only. The migration must be applied before starting the API or running
Universe commands.
