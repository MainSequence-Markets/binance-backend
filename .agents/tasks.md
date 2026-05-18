# Tasks

- Validate `create-asset-category market-cap --asset-class usdm-future` against a real authenticated Main Sequence environment and confirm the expected category membership update on the platform.
- Implement ADR 0001 by adding `BinanceAssetCharacteristics` as a SimpleTable and writing/updating one row whenever a Binance asset is registered or reused.
- Refresh Main Sequence credentials, then re-run `./.venv/bin/binance-connectors register-asset --asset-class usdm-future --symbol BTC/USDT` and confirm whether the asset is created or reused.
- Decide whether test discovery should be isolated from auth-bound `src.data_nodes` imports so `python -m unittest` can run without Main Sequence tokens.
