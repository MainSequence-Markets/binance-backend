# Journal

## 2026-05-18

- Added a category-only CLI flow for top-market-cap Binance USD-M futures universes.
- Added quote-specific top-market-cap category identifiers and applied that contract to the shared market-cap category helpers.
- Updated the top-market-cap filter to exclude the quote asset itself from the candidate base universe.
- Recorded the current full-test-discovery limitation: unauthenticated imports of `src.data_nodes` fail because the Main Sequence SDK asserts on missing auth during module import.
- Added ADR 0001 proposing a `BinanceAssetCharacteristics` SimpleTable with one row per Main Sequence asset `unique_identifier`, updated during asset registration and later refresh workflows.
- Revised ADR 0001 to use a lean core schema plus compressed JSON detail fields instead of promoting most Binance metadata to standalone columns.
- Attempted live CLI registration of `BTC/USDT` as a Binance USD-M future with `./.venv/bin/binance-connectors register-asset --asset-class usdm-future --symbol BTC/USDT`. The run failed because Main Sequence JWT refresh returned `401`, and the SDK could not load `MARKETS_CONSTANTS`.
- Renamed the single-asset CLI flag from `--selector` to `--symbol`, updated the registration request/output payload key to `symbol`, and aligned the docs, tests, and Binance lookup errors with that language.
