# Project Structure

## Repository Layout

- `src/assets/`: Binance asset models, plan builders, and registration helpers
- `src/extractors/`: Binance website-data extraction helpers
- `src/data_nodes/`: DataNode scaffold code
- `src/settings.py`: shared Binance connector constants and QuantLib alias settings
- `scripts/`: focused one-pair and one-contract registration entrypoints
- `data/`: optional local data scratch space
- `dashboards/`: dashboard scaffold code
- `agents/`: agent scaffold code
- `.agents/skills/`: repo-local agent skills, currently including `mainsequence-project`
- `docs/`: formal project documentation
- `astro/`: brief, tasks, record, status, and journal context files

## Main Code Paths

### Asset Helpers

- `src/assets/binance_spot.py`
- `src/assets/binance_options.py`
- `src/assets/binance_usdm_futures.py`
- `src/assets/binance_usdm_delivery_futures.py`
- `src/assets/binance_coinm_futures.py`

These files build the in-memory registration plans and the connector-owned pricing payloads for each Binance market family.

### Shared Settings

`src/settings.py` now holds the shared constants that were previously duplicated across asset modules:

- Binance venue and market-type constants
- Binance `exchangeInfo` URLs
- identifier suffixes
- contract-type constants
- QuantLib currency-alias maps

### Extractors

`src/extractors/market_cap.py` pulls Binance website product data, builds a top-N symbol ranking by estimated USD market capitalization, and can persist the latest state as a stable MainSequence Artifact in the `BinanceConnectors` bucket.

### Focused Scripts

The `scripts/` directory is for narrow operational entrypoints that exercise one registration path at a time. They are useful for dry runs and targeted live checks before attempting broader rollout.

## Current Implementation Boundaries

- The repo is asset-registration heavy and data-ingestion light.
- Formal docs live under `docs/`.
- The dashboard and DataNode areas still reflect scaffold status more than production functionality.
