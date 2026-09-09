# ADR 0009: Portfolio Quote Valuation Asset Configuration

Status: Superseded by [ADR 0010](0010-ms-markets-1-0-13-and-capability-api.md)

Date: 2026-06-10

## Context

ADR 0008 built the Binance market-cap portfolio path around the current
`msm_portfolios` contract:

```text
SignalWeights + valuation_source_instance -> PortfoliosDataNode -> PortfolioWeightsTS + PortfoliosTS
```

The current implementation still blurs three different assets:

```text
held portfolio asset
valuation / quote asset
observable price-source asset
```

For spot crypto this is wrong. A spot account and a spot portfolio hold the base currency asset:

```text
BTC__BINANCE
```

They do not hold the quoted trading pair:

```text
BTC/USDT__BINANCE
```

But the close price used to value `BTC__BINANCE` in a USDT-valued portfolio comes from
`BTC/USDT__BINANCE`.

This is not primarily a rebalance strategy problem. The quote asset defines the portfolio's valuation
currency and therefore the portfolio identity. The rebalance strategy controls how signal weights
become executed weights; it should not be the owner of asset routing or portfolio uniqueness.

## Decision

Add quote/valuation asset to the portfolio configuration, not to a new rebalance strategy.

The portfolio build contract should carry:

```python
PortfolioBuildConfiguration(
    valuation_source_instance=<actual valuation source keyed by priced instruments>,
    valuation_column="close",
    portfolio_prices_frequency="1d",
    valuation_asset_unique_identifier="USDT__BINANCE",
    valuation_resolver_instance=<resolver mapping held assets to priced instruments>,
    execution_configuration=PortfolioExecutionConfiguration(...),
    backtesting_weights_configuration=BacktestingWeightsConfig(
        signal_weights_instance=<signal keyed by held assets>,
        rebalance_strategy_instance=ImmediateSignal(calendar_key="CRYPTO_24_7"),
    ),
)
```

The exact field name can be `valuation_asset_unique_identifier` or
`quote_asset_unique_identifier`; the important rule is that it belongs to portfolio valuation
configuration and participates in portfolio identity/hash.

Do not introduce `ImmediateQuoteCurrency` as the primary path. `ImmediateSignal` can remain the
rebalance policy once portfolio core uses the valuation resolver to build the in-memory valuation
matrix it passes to the strategy.

## Target Model

```text
AssetTable
  BTC__BINANCE          held portfolio asset
  USDT__BINANCE         valuation / quote asset
  BTC/USDT__BINANCE     observable source price asset

BinanceTradeTimeBarsStorage / InterpolatedPricesStorage
  (time_index, asset_identifier=BTC/USDT__BINANCE, close=...)

PortfolioValuationResolver
  config:
    valuation_asset_unique_identifier=USDT__BINANCE
  calculation route:
    BTC__BINANCE -> BTC/USDT__BINANCE
  persisted price rows:
    remain keyed by BTC/USDT__BINANCE

SignalWeightsStorage
  (time_index, signal_uid, asset_identifier=BTC__BINANCE, signal_weight=...)

PortfolioWeightsStorage
  (time_index, portfolio_identifier, asset_identifier=BTC__BINANCE,
   weight=..., price_current=<BTC/USDT close>)

PortfoliosStorage
  (time_index, portfolio_identifier, close=..., return=...)

PortfolioTable
  uid=<portfolio_uid used by TargetPositionsStorage.portfolio_uid>
```

`PortfolioTable.uid` remains the relational identity used by account target-position rows. The
portfolio value and weight time series do not use `PortfolioTable.uid` as their dimension; they use
`PortfolioTable.unique_identifier` as `portfolio_identifier`. A published index is only an optional
reference on the portfolio.

## Required Graph

```text
                              valuation_asset_unique_identifier
                                          USDT__BINANCE
                                                |
                                                v
Market-cap signal asset scope              Portfolio valuation config
  BTC__BINANCE                                  |
  ETH__BINANCE                                  |
       |                                        |
       v                                        |
SignalWeightsTS                                |
  asset_identifier=BTC__BINANCE                |
       |                                        |
       |                                        v
       |                         PortfolioValuationResolver config
       |                           held assets:
       |                             BTC__BINANCE
       |                             ETH__BINANCE
       |                           quote asset:
       |                             USDT__BINANCE
       |                           source price assets:
       |                             BTC/USDT__BINANCE
       |                             ETH/USDT__BINANCE
       |                                        |
       |                                        v
       |                         InterpolatedPrices(ffill)
       |                           persisted rows keyed by source price assets
       |                             BTC/USDT__BINANCE close=...
       |                             ETH/USDT__BINANCE close=...
       |                                        |
       |                                        v
       |                         in-memory valuation frame for calculation
       |                           held asset BTC__BINANCE uses BTC/USDT close
       |                           held asset ETH__BINANCE uses ETH/USDT close
       |                                        |
       +------------------------+---------------+
                                |
                                v
                         PortfoliosDataNode
                         ImmediateSignal
                                |
                                v
               PortfolioWeightsTS(asset_identifier=BTC__BINANCE)
               PortfoliosTS(portfolio_identifier=...)
               PortfolioTable.uid for account target allocations
```

## Required Components

### 1. Portfolio valuation configuration

Add a valuation asset field to the portfolio configuration surface used to build the portfolio hash.

Preferred model:

```python
class PortfolioBuildConfiguration(...):
    valuation_asset_unique_identifier: str | None = None
```

Alternative model:

```python
class PortfolioValuationConfiguration(...):
    valuation_asset_unique_identifier: str
```

and `PortfolioBuildConfiguration` contains `valuation_configuration`.

The field must be serialized in the canonical portfolio configuration. A portfolio valued in
`USDT__BINANCE` is not the same logical portfolio as the same weights valued in `USD__...`,
`USDC__BINANCE`, or `BTC__BINANCE`.

### 2. Portfolio price mapping boundary

The portfolio engine currently assigns prices to weights by asset identifier alignment:

```text
PortfoliosDataNode
  required assets = signal weight columns
  valuation_source.get_df_between_dates(asset_identifier in required assets)
  rebalancer.apply_rebalance_logic(signal_weights, valuations_df, valuation_column)

ImmediateSignal
  pivots valuations_df by asset_identifier
  copies close into price_current for the same asset_identifier
```

Therefore the portfolio engine needs an explicit valuation resolver when held assets and priced
instruments are different.

For spot, persisted source prices must stay correct:

```text
source price row asset_identifier = BTC/USDT__BINANCE
source price row close            = BTC/USDT close
```

During portfolio calculation, the resolver maps:

```text
held portfolio asset BTC__BINANCE -> source price asset BTC/USDT__BINANCE
```

and builds the in-memory price matrix that `ImmediateSignal` needs. That in-memory matrix may align
columns to held assets for calculation, but it must not be persisted as a market price table.

The forbidden persisted shape is:

```text
(time_index, asset_identifier=BTC__BINANCE, close=<BTC/USDT close>)
```

That row is a fake market price because `BTC__BINANCE` is the held currency asset, while the observed
market price belongs to `BTC/USDT__BINANCE`.

So portfolio core does need a narrow override/extension point:

```text
signal held assets -> resolver -> source price assets -> fetch persisted prices
persisted source prices -> resolver -> in-memory valuation prices for held assets
```

The rebalance strategy still does not own this. `ImmediateSignal` should receive valuation prices that
are already aligned to the signal's held assets and then continue doing immediate execution.

### 3. Portfolio valuation resolver

Create a resolver that tells `PortfoliosDataNode` which persisted price assets to read and how to
align those prices to held portfolio assets for calculation.

Working name:

```text
PortfolioValuationResolver
```

Required config:

```python
PortfolioValuationResolverConfig(
    asset_list=["BTC__BINANCE", "ETH__BINANCE"],
    valuation_asset_unique_identifier="USDT__BINANCE",
)
```

Required methods:

```text
required_price_asset_identifiers(portfolio_asset_identifiers)
  derives source price assets from held assets + valuation asset

resolve_source_price_asset_identifier(portfolio_asset_identifier)
  BTC__BINANCE + USDT__BINANCE -> BTC/USDT__BINANCE

build_valuation_price_frame(source_prices, portfolio_asset_identifiers)
  reads source prices keyed by BTC/USDT__BINANCE, ETH/USDT__BINANCE, ...
  returns an in-memory frame aligned to BTC__BINANCE, ETH__BINANCE, ...
  does not persist those rows as market prices
```

This component owns the valuation routing. The rebalance strategy does not.

For incremental update correctness, source price progress checks must use the resolver's source price
assets, while portfolio output progress remains scoped by `portfolio_identifier`.

`PortfolioWeightsStorage.price_current` can still store the valuation price beside the held asset
because that table is portfolio calculation output, not market price storage.

### 4. Binance market-cap portfolio builder

Update `src/portfolios/builder.py` so the scopes are separate:

```text
portfolio held asset scope:
  BTC__BINANCE, ETH__BINANCE, ...

market-cap asset scope:
  BTC__BINANCE, ETH__BINANCE, ...

source price asset scope:
  BTC/USDT__BINANCE, ETH/USDT__BINANCE, ...

valuation asset:
  USDT__BINANCE
```

The builder should:

1. Resolve category members into held portfolio assets.
2. Resolve source price assets from held portfolio assets plus the valuation asset.
3. Build `InterpolatedPrices` for source price assets.
4. Build/configure the portfolio valuation resolver.
5. Pass the real `InterpolatedPrices` source as `PortfolioBuildConfiguration.valuation_source_instance`.
6. Pass `valuation_asset_unique_identifier` and the valuation resolver into the portfolio build
   configuration.
7. Keep `ImmediateSignal` as the rebalance strategy.
8. Build the portfolio unique identifier with the valuation asset. If a published index reference is
   created, its identifier must also include the valuation asset, but it must not become the portfolio
   storage identity.

Example identifier rule:

```text
BINANCE__TOP_20_MCAP__PORTFOLIO
```

The category identifier is quote-independent. A different valuation asset must still produce a
different portfolio configuration hash; if valuation becomes part of portfolio identity, it must be
encoded outside the category identifier.

### 5. Signal construction

The market-cap signal should emit held portfolio assets.

For spot:

```text
market-cap row asset_identifier = BTC__BINANCE
signal row asset_identifier     = BTC__BINANCE
portfolio weight asset          = BTC__BINANCE
```

There is no need to map market cap to `BTC/USDT__BINANCE` for the portfolio. The quoted pair is only
a price-source route used by the portfolio valuation resolver.

## No Explicit Persisted Map

Do not persist a static map from held assets to source price assets.

The source price asset is derived from:

```text
held portfolio asset
valuation asset
exchange/source convention
```

For Binance spot:

```text
base symbol = BTC from BTC__BINANCE
quote symbol = USDT from USDT__BINANCE
source price asset = BTC/USDT__BINANCE
```

The implementation may validate that the derived source price asset exists in `AssetTable` or in
`BinanceAssetCharacteristics`, but the route is deterministic from the held asset plus valuation
asset.

## Futures Treatment

Futures keep the same portfolio configuration model.

For USD-M futures:

```text
held portfolio asset = BTC/USDT__BINANCE_FUTURES
valuation asset      = USDT__BINANCE
source price asset   = BTC/USDT__BINANCE_FUTURES
market-cap asset     = BTC__BINANCE
```

The valuation asset still belongs to portfolio configuration and identity. The route resolver simply
returns the futures instrument itself when it already represents the quoted tradable instrument.

NAV and exposure semantics may diverge later for futures, but that is a valuation-resolver/account
allocation concern. It should not force spot portfolios to hold quoted pair assets.

## Migration Impact

This ADR should not require a Binance project table migration if the new valuation asset field is
stored in existing portfolio configuration metadata.

It may require an ms-markets migration only if ms-markets chooses to add a physical
`valuation_asset_uid` or `valuation_asset_unique_identifier` column to portfolio metadata tables.

Identity impact:

- `valuation_asset_unique_identifier` must participate in the portfolio configuration hash.
- Portfolio unique identifiers should include the valuation asset. Any optional published index
  reference should also include the valuation asset, but portfolio storage remains keyed by
  `PortfolioTable.unique_identifier`.
- Existing portfolios built without valuation asset configuration should not be silently treated as
  equivalent to valuation-aware portfolios.

## Validation

Implementation is correct when:

1. A spot market-cap portfolio emits `SignalWeightsStorage.asset_identifier = BTC__BINANCE`.
2. The price-source branch reads `BTC/USDT__BINANCE` from interpolated source prices.
3. Persisted interpolated source prices remain keyed by `BTC/USDT__BINANCE`.
4. `PortfolioWeightsStorage.asset_identifier = BTC__BINANCE`.
5. `PortfolioWeightsStorage.price_current` equals the `BTC/USDT__BINANCE` close at the same
   timestamp.
6. `PortfoliosStorage` writes one series under the expected valuation-aware `portfolio_identifier`.
7. `PortfolioTable.uid` is returned by the builder and can be used in
   `TargetPositionsStorage.portfolio_uid`.
8. Changing the valuation asset changes the portfolio identifier and/or configuration hash.
9. No spot portfolio output stores `BTC/USDT__BINANCE` as the held portfolio asset.
