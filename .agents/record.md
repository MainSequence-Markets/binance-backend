# Record

- Project path: `/Users/jose/mainsequence/main-sequence-workbench/projects/binance-connectors-142`
- Project id: `142`
- SDK version verified by `mainsequence project current --debug`: `3.19.17`
- Current packaged CLI entrypoints:
  - `binance-connectors`
  - `create-asset-category`
  - `register-asset`
  - `register-top-market-cap-assets`
  - `run-bars-datanode`
- Futures market-cap category command:
  - `./.venv/bin/binance-connectors create-asset-category market-cap --asset-class usdm-future --top-n 10 --quote-asset USDT`
- Single-asset registration command:
  - `./.venv/bin/binance-connectors register-asset --asset-class usdm-future --symbol BTC/USDT`
- Quote-specific category identifier pattern:
  - `BINANCE__TOP_<N>_MCAP_SPOT__<QUOTE>`
  - `BINANCE__TOP_<N>_MCAP_USDM_FUTURE__<QUOTE>`
