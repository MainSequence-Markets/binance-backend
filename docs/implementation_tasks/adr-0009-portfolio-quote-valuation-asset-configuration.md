# ADR 0009 Implementation Tasks: Portfolio Quote Valuation Asset Configuration

Source decision: [ADR 0009](../adr/0009-portfolio-quote-valuation-asset-configuration.md)

Status: Superseded by the implemented ms-markets 1.0.13 graph in
[ADR 0010](../adr/0010-ms-markets-1-0-13-and-capability-api.md)

## Success Criteria

The implementation is complete when a Binance spot market-cap portfolio can hold spot currency assets
while valuing them through an explicit quote asset:

```text
held portfolio asset:  BTC__BINANCE
valuation asset:       USDT__BINANCE
persisted price asset: BTC/USDT__BINANCE
```

Required outcomes:

1. `SignalWeightsStorage.asset_identifier` stores held assets such as `BTC__BINANCE`.
2. Persisted price rows remain keyed by actual priced instruments such as `BTC/USDT__BINANCE`.
3. No persisted price table writes fake rows such as:

   ```text
   (time_index, asset_identifier=BTC__BINANCE, close=<BTC/USDT close>)
   ```

4. `PortfolioWeightsStorage.asset_identifier` stores held assets such as `BTC__BINANCE`.
5. `PortfolioWeightsStorage.price_current` stores the valuation price used for the held asset at that
   timestamp.
6. `PortfolioTable.uid` remains the account target allocation identity through
   `TargetPositionsStorage.portfolio_uid`.
7. Changing the valuation asset changes the portfolio identity/hash.

## Non-Goals

- Do not create a new primary rebalance strategy such as `ImmediateQuoteCurrency`.
- Do not persist a static held-asset to price-asset map.
- Do not persist valuation prices as market price rows keyed by held assets.
- Do not add Binance project migrations unless a project-owned table shape actually changes.
- Do not move account valuation resolver semantics into portfolio construction. Account NAV/exposure
  resolution remains a separate account workflow concern.

## Task 1: Add ms-markets Portfolio Valuation Configuration

Owner: `msm_portfolios`

Add valuation asset configuration to the portfolio build contract.

Target area:

```text
msm_portfolios.configuration.PortfolioBuildConfiguration
```

Required design:

```python
PortfolioBuildConfiguration(
    valuation_source_instance=<actual source valuations>,
    valuation_asset_unique_identifier="USDT__BINANCE",
    valuation_resolver_instance=<resolver>,
    ...
)
```

Implementation notes:

- Prefer `valuation_asset_unique_identifier` over a bare symbol so the value is unambiguous.
- Include the valuation asset in canonical portfolio configuration serialization.
- Include the valuation resolver configuration in canonical portfolio configuration serialization.
- Preserve backward compatibility by allowing the valuation fields to be absent. If absent, existing
  behavior remains identity mapping: signal assets are the same as valuation-source assets.

Validation:

- Unit test that two otherwise identical portfolio configurations with different valuation assets
  produce different canonical payloads/hashes.
- Unit test that old configurations without a valuation resolver still serialize and run under the
  existing identity-price behavior.

## Task 2: Add ms-markets Portfolio Valuation Resolver Contract

Owner: `msm_portfolios`

Create a resolver interface used by portfolio core to translate held assets into persisted price
assets for calculation.

Proposed contract:

```python
class PortfolioValuationResolverBase(BaseModel):
    valuation_asset_unique_identifier: str | None = None

    def required_source_asset_identifiers(
        self,
        portfolio_asset_identifiers: list[str],
    ) -> list[str]:
        return portfolio_asset_identifiers

    def build_valuation_price_frame(
        self,
        source_prices: pd.DataFrame,
        portfolio_asset_identifiers: list[str],
        valuation_column: str,
    ) -> pd.DataFrame:
        return source_prices
```

Required behavior:

- Default resolver is identity mapping for current workflows.
- Non-identity resolver returns source asset identifiers for valuation-source fetches.
- Non-identity resolver builds only an in-memory valuation frame aligned to held portfolio assets.
- The resolver must not persist market prices.

Validation:

- Unit test identity resolver returns unchanged asset identifiers and unchanged price frame.
- Unit test a quote resolver maps `BTC__BINANCE + USDT__BINANCE` to `BTC/USDT__BINANCE` and builds an
  in-memory frame aligned to `BTC__BINANCE`.

## Task 3: Wire Resolver Into `PortfoliosDataNode`

Owner: `msm_portfolios`

Update portfolio core to use the resolver at the price-fetch and price-alignment boundary.

Target methods:

```text
msm_portfolios.data_nodes.portfolios.PortfoliosDataNode._preflight_required_valuation_asset_identifiers
msm_portfolios.data_nodes.portfolios.PortfoliosDataNode._required_valuation_asset_identifiers
msm_portfolios.data_nodes.portfolios.PortfoliosDataNode._calculate_portfolio_workflow_values
```

Required changes:

1. Derive held assets from signal weights and previous portfolio weights as today.
2. Pass those held assets through `valuation_resolver.required_price_asset_identifiers(...)` before
   reading `valuation_source`.
3. Fetch persisted prices using the returned source price asset identifiers.
4. Pass the fetched source prices through
   `valuation_resolver.build_valuation_price_frame(...)`.
5. Pass the in-memory valuation frame to `ImmediateSignal.apply_rebalance_logic(...)`.
6. Pass the same in-memory valuation frame to portfolio return calculation so returns are computed
   against held asset columns.

Important boundary:

```text
persisted prices:
  BTC/USDT__BINANCE close=...

in-memory valuation frame:
  BTC__BINANCE uses BTC/USDT__BINANCE close
```

Validation:

- Unit test that `PortfoliosDataNode` queries the valuation source for `BTC/USDT__BINANCE` when the signal
  asset is `BTC__BINANCE` and valuation asset is `USDT__BINANCE`.
- Unit test that `ImmediateSignal` receives a valuation frame whose asset columns align with the
  signal assets.
- Unit test that no valuation-source write path persists `BTC__BINANCE` with `BTC/USDT` close.
- Regression test old equal-weight workflows where signal asset equals valuation-source asset.

## Task 4: Implement Binance Quote Valuation Resolver

Owner: Binance connector project, likely reusable later in `msm_portfolios` if generalized.

Add a Binance-specific resolver that derives source price assets from held assets and the valuation
asset.

Proposed module:

```text
src/portfolios/valuation.py
```

Proposed classes:

```python
class BinanceQuoteValuationResolverConfig(BaseModel):
    valuation_asset_unique_identifier: str


class BinanceQuoteValuationResolver(PortfolioValuationResolverBase):
    ...
```

Required behavior:

- Spot held asset:

  ```text
  BTC__BINANCE + USDT__BINANCE -> BTC/USDT__BINANCE
  ```

- USD-M futures held asset:

  ```text
  BTC/USDT__BINANCE_FUTURES + USDT__BINANCE -> BTC/USDT__BINANCE_FUTURES
  ```

- Market-cap reference remains base currency:

  ```text
  BTC/USDT__BINANCE_FUTURES -> BTC__BINANCE
  ```

- Validate the derived source price asset exists in the selected price source universe or asset
  characteristics. Fail fast with the held asset, valuation asset, and derived source asset in the
  error message.

Validation:

- Unit test spot source asset derivation for `BTC__BINANCE`.
- Unit test futures source asset derivation for `BTC/USDT__BINANCE_FUTURES`.
- Unit test missing source price asset raises a deterministic error.
- Unit test the resolver never emits rows intended for persisted market-price storage.

## Task 5: Update Binance Market-Cap Portfolio Builder

Owner: Binance connector project

Update `src/portfolios/builder.py` so the asset scopes are separated.

Current problem:

```text
asset_identifiers currently act as:
  category member
  signal asset
  market-cap asset
  price-source asset
  portfolio-held asset
```

Required scopes:

```text
held portfolio assets:
  BTC__BINANCE, ETH__BINANCE, ...

market-cap assets:
  BTC__BINANCE, ETH__BINANCE, ...

source price assets:
  BTC/USDT__BINANCE, ETH/USDT__BINANCE, ...

valuation asset:
  USDT__BINANCE
```

Required builder changes:

1. Add explicit `valuation_asset_unique_identifier` or equivalent argument.
2. Resolve category members as held portfolio assets for spot portfolios.
3. Build the Binance valuation resolver with that valuation asset.
4. Ask the resolver for source price assets before constructing `InterpolatedPrices`.
5. Construct `InterpolatedPrices` with source price assets, not held spot assets.
6. Construct market-cap signal asset scope with held/base assets.
7. Pass actual source price node plus valuation resolver into `PortfolioBuildConfiguration`.
8. Keep `ImmediateSignal(calendar_key=PORTFOLIO_CALENDAR_IDENTIFIER)`.
9. Return and log both held asset count and source price asset count.

Validation:

- Unit test builder sends `BTC/USDT__BINANCE` into `InterpolatedPricesConfig.asset_list`.
- Unit test builder sends `BTC__BINANCE` into the market-cap signal scope.
- Unit test builder passes `valuation_asset_unique_identifier` into portfolio configuration.
- Unit test builder keeps `ImmediateSignal` as the rebalance strategy.

## Task 6: Update Portfolio And Index Identifiers

Owner: Binance connector project

Current helper:

```python
build_portfolio_unique_identifier(asset_category_unique_identifier)
```

Current output:

```text
BINANCE__TOP_20_MCAP__PORTFOLIO
```

Required behavior:

- Keep valuation asset explicit; the market-cap category identifier must remain quote-independent.
- The category identity and valuation asset must not be silently conflated.
- The portfolio identifier must change when the valuation asset changes.
- If the portfolio also has a published index reference, that published index identifier must change
  when the valuation asset changes, but it must not be used as the portfolio storage/progress identity.

Proposed helper signatures:

```python
build_portfolio_unique_identifier(
    asset_category_unique_identifier: str,
    valuation_asset_unique_identifier: str,
) -> str

build_published_index_unique_identifier(
    asset_category_unique_identifier: str,
    valuation_asset_unique_identifier: str,
) -> str
```

Possible output:

```text
BINANCE__TOP_20_MCAP__VALUED_IN__USDT__BINANCE__PORTFOLIO
BINANCE__TOP_20_MCAP__VALUED_IN__USDT__BINANCE__INDEX
```

The exact string can be refined, but it must be deterministic and include the full valuation asset
unique identifier or a collision-safe normalized representation.

Validation:

- Unit test different valuation assets generate different portfolio identifiers.
- Unit test portfolio graph preflight/progress uses the portfolio unique identifier, not the published
  index identifier.
- Unit test same inputs generate stable identifiers.
- Unit test existing category identifiers remain accepted.

## Task 7: Update Example Workflow And CLI

Owner: Binance connector project

Update:

```text
examples/full_account_portfolio_workflow.py
src/cli/main.py
src/portfolios/flow.py
```

Required behavior:

- Expose valuation asset as an explicit CLI/example argument.
- Default spot valuation asset to `USDT__BINANCE` when existing `--quote-asset USDT` is used.
- Print held portfolio assets separately from source price assets.
- Keep explicit logs for:
  - valuation asset
  - held portfolio asset count
  - source price asset count
  - source price asset examples
  - market-cap asset examples
  - portfolio unique identifier
  - portfolio uid

Validation:

- CLI parser test for valuation asset argument/default.
- Example smoke test with mocked or offline graph objects proving the selected scopes are logged and
  passed through.

## Task 8: Documentation Updates

Owner: Binance connector project and ms-markets docs

Update project docs after implementation:

```text
docs/adr/0008-market-cap-portfolios-from-asset-categories.md
docs/portfolios/index.md
docs/portfolios/market_cap_interpolated_prices_graph.md
docs/operations/cli.md
```

Required updates:

- Explain held asset vs valuation asset vs source price asset.
- Explicitly forbid persisted fake market price rows.
- Show the portfolio identifier rule with valuation asset.
- Show spot and futures examples.
- Document the no-migration expectation unless ms-markets adds physical metadata columns.

Validation:

- `docs/SUMMARY.md` links all new pages.
- No docs claim that spot portfolios hold `BTC/USDT__BINANCE`.
- No docs claim that `PortfolioValuationResolver` persists price rows.

## Task 9: End-To-End Validation

Owner: Binance connector project

Run after ms-markets contract and project adapter are implemented.

Required checks:

1. Prepare/migrate required ms-markets and project MetaTables.
2. Register spot assets and account snapshot assets.
3. Run the market-cap portfolio example with valuation asset `USDT__BINANCE`.
4. Verify `SignalWeightsStorage` assets are held assets.
5. Verify persisted `InterpolatedPrices` assets are source price assets.
6. Verify `PortfolioWeightsStorage` assets are held assets and `price_current` matches source closes.
7. Verify `PortfolioTable.uid` is used in the account target-position row.
8. Verify no persisted price rows exist with:

   ```text
   asset_identifier=BTC__BINANCE
   close=<BTC/USDT close>
   ```

Evidence to capture:

- command used
- portfolio unique identifier
- portfolio uid
- valuation asset
- sample signal rows
- sample source price rows
- sample portfolio weight rows
- account target-position row containing `portfolio_uid`
