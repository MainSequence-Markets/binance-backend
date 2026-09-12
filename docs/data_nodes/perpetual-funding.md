# Binance USD-M Perpetual Funding

ADR 0014 adds one canonical public funding-event dataset for registered Binance
USD-M perpetual Futures:

```text
BinancePerpetualFundingRateTS
  (time_index, asset_identifier, source_event_identifier, source_revision)
    -> observed_at, funding_rate, mark_price, rate_type
```

`asset_identifier` is the canonical ms-markets `Future` identity, for example
`BTC/USDT__BINANCE_FUTURES`. It is not the market-cap base-currency identity.
All portfolios share this table; users do not configure its MetaTable UID.

`BinancePerpetualFundingRateDataNode` accepts an explicit internal scope of
registered Future identifiers, resolves Binance symbols and contract metadata
from `BinanceAssetCharacteristics`, and rejects non-perpetual, non-USD-M, or
inconsistently settled Futures. It reads settled observations from Binance's
USD-M funding-rate history endpoint, follows its inclusive ascending pagination,
and stores provider events as immutable revisions.

The economic and as-known timestamps are identical in version one because a
settled funding outcome is treated as observable at Binance's settlement
timestamp. `Regular` and `Special` rows can coexist at the same timestamp;
their source-event identities therefore include the rate type.
If multiple revisions of one provider event are present, the accounting
adapter blocks. ms-markets 1.0.16 does not yet release correction-tail replay,
so the connector neither applies both revisions nor silently selects one.

The programmatic runner is:

```python
from src.funding import run_binance_perpetual_funding_rate_datanode

run_binance_perpetual_funding_rate_datanode(
    ["BTC/USDT__BINANCE_FUTURES", "ETH/USDT__BINANCE_FUTURES"]
)
```

The runtime attaches to the table created by migration `0011`; it does not
create storage dynamically.

## Accounting Adapter

`BinanceUsdmPerpetualFundingCashFlowModel` implements the ms-markets 1.0.16
`PositionCashFlowModel` contract. It reads the position held before a
same-timestamp execution and calculates:

```text
amount = -signed_position_quantity * contract_size * mark_price * funding_rate
```

The model returns a cash-delta batch. The upstream accounting reducer owns the
authoritative `PortfolioEventLedgerTS`; `PortfolioStateTS` and
`PortfolioCashFlowsTS` are rebuildable projections and are never written by the
connector model.

`build_binance_usdm_funding_cash_flow_model(...)` resolves the one funding
table internally and derives immutable contract terms from registered Future
sidecars. Version one requires the Future's funding settlement Asset to match
the portfolio valuation Asset. After ingestion, the Portfolio Job fails closed
if any Future in the complete historical signal scope still has no settled
funding event.

## Position-Aware Integration

The provider dataset and cash-flow kernel are composed with ms-markets 1.0.16
`PortfolioEngine`, strategy-owned `TargetWeightExecutionModel`, and explicit
`InstrumentExecutionSpec` terms. Registration persists the exact Binance
quantity step and a normalized execution-terms revision.

`BinancePortfolioMarkTS` is the separate canonical daily execution-mark
adapter. `BinanceUsdmVariationMarginCashFlowModel` settles mark-to-mark price
P&L before same-time execution, while
`BinanceUsdmVariationMarginValuationModel` assigns zero fair value to already
settled perpetual positions. Funding and price P&L therefore enter settled cash
once each. `PortfolioEventLedgerTS` remains the sole authoritative output, and
the API reads pure ledger projections without accepting storage UIDs. Spot
portfolios are unchanged.

See [ADR 0014](../adr/0014-binance-perpetual-funding-portfolio-accounting.md)
for the complete decision and remaining phases.
