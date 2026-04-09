# Journal

## Implemented

- Bootstrapped the local toolchain with the MainSequence CLI and built the project `.venv` with `mainsequence project build_local_venv --path .`.
- Added `src/assets/binance_spot.py` to plan and later register Binance SPOT currencies and spot pairs without relying on FIGI.
- Standardized Binance-scoped unique identifiers as `<ASSET>__BINANCE` for currencies and `<BASE>/<QUOTE>__BINANCE` for spot pairs.
- Added a pricing-configuration model that records `asset_kind`, `base_asset`, `quote_asset`, Binance symbol metadata, and QuantLib currency metadata when a QuantLib currency exists or can be proxied.
- Added `build_single_spot_pair_registration_plan(...)` and `scripts/register_single_spot_asset.py` for targeted test registration of a single pair such as `BTC/USDT`.
- Executed a live BTC/USDT registration and confirmed the following MainSequence `Asset` ids:
  - `BTC__BINANCE` -> `94338`
  - `USDT__BINANCE` -> `94339`
  - `BTC/USDT__BINANCE` -> `94340`
- Added `src/assets/binance_options.py` to build Binance options-venue currency assets and option contracts as custom MainSequence `Asset` objects.
- Standardized Binance options unique identifiers as `<ASSET>__BINANCE_OPTIONS` for options-venue currencies and `<BASE>/<QUOTE>_<EXPIRY>_<STRIKE>_<SIDE>__BINANCE_OPTIONS` for option contracts.
- Added `build_single_option_registration_plan(...)` and `scripts/register_single_option.py` for targeted test registration of a single Binance option contract.
- Added `src/assets/binance_usdm_futures.py` to build Binance USDM futures-venue currency assets and perpetual assets as custom MainSequence `Asset` objects.
- Standardized Binance USDM futures unique identifiers as `<ASSET>__BINANCE_FUTURES` for futures-venue currencies and `<BASE>/<QUOTE>__BINANCE_FUTURES` for perpetuals.
- Added `build_single_usdm_perpetual_registration_plan(...)` and `scripts/register_single_usdm_future.py` for targeted test registration of a single contract such as `BTC/USDT`.
- Added futures pricing configuration fields for `base_asset`, `quote_asset`, `margin_asset`, `contract_type`, and an optional spot reference unique identifier.
- Refreshed the project token and verified the new USDM futures flow locally without hitting the registry.
- Confirmed the focused dry-run for `BTC/USDT` produces:
  - `BTC__BINANCE_FUTURES`
  - `USDT__BINANCE_FUTURES`
  - `BTC/USDT__BINANCE_FUTURES`
  - `spot_reference_unique_identifier = BTC/USDT__BINANCE`
- Confirmed the full live Binance USDM plan currently builds `642` futures-venue currency assets and `673` perpetual assets from `exchangeInfo`.
- Verified locally that the full live Binance options plan currently builds `7` options-venue currencies and `1516` tradable option contracts from `exchangeInfo`.
- Verified locally that a focused dry-run option preview produces an options contract unique identifier such as `BTC/USDT_260327_100000_C__BINANCE_OPTIONS`.
- Added `src/assets/binance_usdm_delivery_futures.py` to build active Binance USD-M dated futures (`CURRENT_QUARTER` and `NEXT_QUARTER`) with expiry-aware unique identifiers.
- Added `src/assets/binance_coinm_futures.py` to build active Binance COIN-M perpetual and dated futures in a separate venue namespace.
- Added focused test runners:
  - `scripts/register_single_usdm_delivery_future.py`
  - `scripts/register_single_coinm_future.py`
- Verified locally that the full live plan builders currently produce:
  - `12` Binance USD-M futures currencies and `4` active dated futures
  - `29` Binance COIN-M futures currencies, `28` active perpetuals, and `10` active dated futures
- Verified that `mainsequence` version `3.15.4` documents `mainsequence.instruments` around rates and fixed income rather than futures or perpetuals.
- Added project documentation pages under `docs/` plus a minimal `mkdocs.yml`, and updated the root `README.md` with the docs map.

## Failed

- Initial SDK inspection could not proceed because the local environment did not have `python` or the `mainsequence` CLI available on `PATH`.
- The first MainSequence CLI install attempt failed while downloading the `quantlib` wheel because of a transient DNS lookup error against `files.pythonhosted.org`.
- The first live BTC/USDT registry attempt used the `asset_currency_pair` endpoint and failed with a server-side `500`. That path was removed after clarifying that spot pairs should be normal `Asset` objects in this project.

## Failed Due to Possible MainSequence Issue

- The current SDK exposes `Asset` and `AssetCurrencyPair`, but it does not expose a first-class FX or crypto spot instrument model comparable to the fixed-income helpers under `mainsequence.instruments`.
- Because of that gap, the project currently stores Binance-specific pricing configuration as connector-owned JSON rather than as a rebuildable SDK instrument type.
- The `asset_currency_pair` endpoint responded with a generic `500` instead of a validation-level client error when it received the wrong spot-pair payload shape. Suggested SDK and backend improvement: return a serializer-level `4xx` response with actionable field errors for unsupported payloads.
- Suggested SDK improvement: add a supported FX or crypto spot instrument model plus a helper equivalent to `add_instrument_pricing_details_from_ms_instrument(...)` so custom spot assets can round-trip through `current_pricing_detail` without connector-specific payload contracts.
- The SDK exposes `AssetFutureUSDM`, but it still depends on `AssetCurrencyPair`, which does not match the simpler custom-asset registry path already validated for this connector. Suggested SDK improvement: add a first-class helper that can materialize a futures instrument from venue-scoped custom assets without requiring a separate `AssetCurrencyPair` registry object.
- The installed MainSequence SDK does not expose a documented options instrument model or option-specific constants for Binance options. Suggested SDK improvement: add a first-class option asset model or document the recommended custom-asset path for crypto options, including exchange-code and security-type conventions.
- The current constants surface exposes `BINANCE_FUTURES_EV_SYMBOL` for Binance futures, but it does not expose a separate COIN-M exchange constant. Suggested SDK improvement: expose a distinct COIN-M venue constant if the platform intends to differentiate USD-M and COIN-M exchange codes at the asset layer.
- The official instruments knowledge base currently emphasizes bonds, swaps, and positions, and does not document a futures or perpetual pricing model. Suggested SDK improvement: either document a supported futures path or explicitly state that futures/perpetual pricing is not yet part of `mainsequence.instruments`.
- A live asset lookup failed with `requests.exceptions.JSONDecodeError` while `make_request()` was handling `Asset.query(...)`. Source inspection shows `make_request()` does not parse the asset-query response body itself; the most likely failing JSON parse is `JWTAuthProvider.refresh()` on the auth refresh response. Suggested SDK improvement: log the actual failing URL, status code, content type, and first bytes of the response body when auth refresh or request parsing fails, instead of attributing the error to the outer asset-query URL.

## Current Tasks Snapshot

- Repeat the Binance asset registration flow in a dedicated test namespace before rolling out the full SPOT universe.
- Confirm the exact backend serializer contract for custom spot-pair `Asset` registration beyond the BTC/USDT case, especially the `snapshot` and `venue_specific_properties` fields.
- Decide whether the custom pricing configuration should be attached immediately through `current_pricing_detail` or wait for an SDK-native spot instrument type.
- Validate a focused Binance USDM futures registration in a dedicated test namespace before rolling out the full perpetual universe.
- Confirm the exact backend serializer contract for perpetual custom `Asset` registration with MainSequence futures constants and venue-specific metadata.
- Decide whether USDM perpetuals should remain custom `Asset` objects or migrate to `AssetFutureUSDM` once the SDK supports a plain-asset currency-pair workflow.
- Validate a focused Binance options registration in a dedicated test namespace before rolling out the full options universe.
- Confirm the exact backend serializer contract for custom option `Asset` registration, especially the local `security_type = OPTION` convention and the reuse of `BINANCE_EV_SYMBOL`.
- Validate a focused Binance USD-M dated-future registration in a dedicated test namespace before rolling out the full delivery-futures universe.
- Validate a focused Binance COIN-M registration in a dedicated test namespace before rolling out the full COIN-M universe.
- Confirm whether COIN-M should keep reusing `BINANCE_FUTURES_EV_SYMBOL` or move to a dedicated MainSequence exchange constant once one exists.
- Expand the docs once real DataNodes and dashboards are implemented beyond the current scaffold.

## Error Resolution Check

- Missing local Python and CLI tooling: resolved by installing `uv`, provisioning Python `3.11.15`, installing the MainSequence CLI, and building the local `.venv`.
- QuantLib wheel download failure: resolved by retrying the install after the transient DNS issue cleared.
- First live registry attempt failed because the wrong MainSequence object type was used for the spot pair. The implementation was then corrected to use normal custom `Asset` registration for `BTC/USDT__BINANCE`.
- After the object-type correction, the live BTC/USDT registry run succeeded and the three expected `Asset` objects were visible through `Asset.filter_with_asset_class(...)`.

## 2026-03-29

- Verified that `AGENTS.md` and `.agents/skills/mainsequence-project/SKILL.md` match their canonical scaffold copies.
- Added the missing Astro scaffold files: `astro/brief.md`, `astro/record.md`, and `astro/status.md`.
- Refactored shared Binance connector constants and QuantLib alias maps into `src/settings.py` and updated the asset modules to import from that settings module.
- Added `src/http_utils.py` so Binance fetches share one SSL-aware HTTP path, including a macOS fallback to the local `.venv` `certifi` bundle and CA-bundle env overrides.
- Added `src/extractors/market_cap.py` to fetch Binance website product data, estimate USD market cap, and persist top-N symbol snapshots as MainSequence Artifacts.
- Expanded the project documentation under `docs/` with a clearer project map, structure page, settings page, agent-contract page, and `docs/SUMMARY.md`.
- Updated `README.md` and `mkdocs.yml` to match the current documentation layout.
- Verified the refactor with `python3 -m py_compile` and successful imports from `./.venv/bin/python`.
- Verified that both `python3` and `./.venv/bin/python` resolve the shared fetch helper to the project venv `certifi` bundle on this machine.
- Verified that the extractor wrote a 100-row CSV snapshot after handling Binance’s compressed website API responses.
- Refactored `scripts/register_single_spot_asset.py` so it now fetches the top-N market-cap assets, filters to Binance SPOT pairs quoted in `USDT`, and registers only the currencies needed by that filtered pair set.
- Verified a live dry run with `--top-n 10`; it matched 9 spot pairs and built the corresponding 10 currency assets, including the shared `USDT` quote currency.
- Removed the `--execute` flag from `scripts/register_single_spot_asset.py`; the script now always performs the registration path after building the filtered top-N plan.
- Replaced the old local CSV persistence path in the market-cap extractor with a MainSequence Artifact flow that creates or reuses a `BinanceConnectors` bucket and uploads the latest state CSV through `Artifact.upload_file(...)`.
- Changed the artifact naming logic so market-cap state uses a stable logical name per extraction size, such as `market_cap_top_100.csv`, and replaces the previous artifact instead of keeping dated versions.
- Refactored the Binance spot registration flow so it first queries MainSequence by `unique_identifier`, previews the existing-versus-missing split, and only registers the missing currency and spot-pair assets.
- Verified the new lookup-first registration flow locally with a fake MainSequence client: one existing currency stayed in the existing set, one missing currency was created, and the missing spot pair was created.
- Added artifact-backed market-cap state loading so the registration workflows can read `market_cap_top_<N>.csv` from MainSequence by default and only refresh from Binance when explicitly requested.
- Added `scripts/register_asset.py` as the canonical top-N asset registration entrypoint, with `spot` and `usdm-future` modes plus a `--force-refresh-top-n-market-cap-state` flag.
- Refactored Binance USDM perpetual registration so it filters to trading futures whose pairs are present in the selected top-market-cap spot universe, queries MainSequence for existing futures assets first, and only registers the missing futures currencies and perpetuals.
- Replaced the old spot and USDM entrypoints with thin compatibility wrappers around `scripts/register_asset.py`.
- Adjusted `scripts/register_asset.py` so both asset classes now no-op cleanly when the filtered top-N market set is empty instead of raising from the plan builder.
- Removed the temporary shim scripts `scripts/register_single_spot_asset.py` and `scripts/register_single_usdm_future.py` so `scripts/register_asset.py` is the only top-N spot/USDM registration entrypoint.
- Verified the new market-cap artifact CSV parse helper locally.
- Verified the new lookup-first USDM futures registration flow locally with a fake MainSequence client: one existing futures currency stayed in the existing set, one missing futures currency was created, and the missing perpetual was created.
- No live MainSequence backend validation was run as part of this documentation and settings refactor.
- Began the Binance DataNode migration analysis by reading the latest MainSequence `knowledge/data_nodes.md`, current SDK `DataNode` and `DataNodeConfiguration` code paths, and the legacy Binance time-series implementation in the external `data-connectors` checkout.
- Identified the main migration gaps: removed `_ARGS_IGNORE_IN_STORAGE_HASH`, strict `config=` construction, required separation between dataset meaning and updater scope, missing table/column metadata, and legacy dependence on old asset classes such as `AssetCurrencyPair` and `AssetFutureUSDM`.
- Confirmed that the legacy Binance node logic itself is split between two useful data paths that can be migrated independently: pre-aggregated kline downloads and raw-trade aggregation into time or imbalance bars.
- Implemented `src/data_nodes/binance_bars.py` with `BinanceKlineBarsNode`, `BinanceTradeTimeBarsNode`, and `BinanceTradeImbalanceBarsNode` plus the corresponding config models for the current MainSequence SDK.
- Rebuilt the asset-universe resolution path around the venue-specific metadata stored on the custom Binance assets already registered by this repository instead of the legacy `AssetCurrencyPair` and `AssetFutureUSDM` assumptions.
- Added production metadata methods for the new bar nodes through `get_table_metadata()` and `get_column_metadata()`.
- Added generalized raw-file materialization that defaults to Binance Vision but can also use `BINANCE_RAW_FILE_CACHE_DIR` and `BINANCE_RAW_FILE_MIRROR_ROOT` so large raw zip files can be served from a local or remote persisted-file endpoint.
- Limited the first-pass DataNode scope to registered Binance spot pairs and registered Binance USD-M perpetuals; Binance options, USD-M delivery futures, and COIN-M futures remain out of scope for the first implementation.
- Moved the non-DataNode support logic out of `src/data_nodes/binance_bars.py` into `src/binance_bars_support.py` so the DataNode module only contains config models and DataNode classes.
- Removed the redundant `src/data_nodes/nodes.py` re-export file and kept `src/data_nodes/__init__.py` as the package export surface.
- Updated `README.md` and the docs pages for DataNodes, operations, settings, project structure, index, and asset registration to reflect the implemented DataNode architecture and the raw-file mirror/cache controls.
- Verified the new DataNode module with `python3 -m py_compile`; no DataNode run was performed.
- A plain Python import of `src.data_nodes` without sourced MainSequence auth env failed during SDK bootstrap with `Authentication env is missing`. This is consistent with the current SDK import path rather than a failure in the Binance node logic itself.
- Added native `s3://bucket[/prefix]` raw-file mirror support to `src/binance_bars_support.py` with an optional endpoint override for S3-compatible backends such as MinIO.
- Added `boto3` as the optional `s3` extra through `uv`, so S3-compatible raw-file mirrors can be enabled without making the base project install carry an S3 client.
- Added raw-file prefix override env variables so spot and USD-M data can be stored under deployment-specific prefixes while the node logic keeps its symbol/date path conventions.
- Updated the local `.env` with the raw-file mirror variables needed for an S3-compatible deployment-specific setup.
- Kept the formal docs generic: they now describe which environment variables must be configured and what behavior they enable, without hardcoding deployment-specific hosts.
- Extracted the top-market-cap spot and USDM universe-selection logic from `scripts/register_asset.py` into `src/market_universe.py` so it can be reused by DataNode workflows without script-to-script imports.
- Added `scripts/run_daily_trade_bars.py`, which loads the repo `.env`, resolves the top market-cap spot or USDM universe, builds `BinanceTradeTimeBarsNode(frequency_id='1d')`, checks that the required assets are already registered, and then runs one update cycle.
- Updated the operations, project-structure, README, and DataNode docs to include the new daily trade-bar runner entrypoint.
- Fixed the market-cap artifact helper so `get_market_cap_entries(...)` now creates and persists `market_cap_top_<N>.csv` automatically on first use when the artifact is missing, instead of failing unless the caller passes a refresh flag.
- Refactored `src/market_universe.py` so it now also builds and refreshes `BINANCE__TOP_<N>_MCAP_SPOT` and `BINANCE__TOP_<N>_MCAP_USDM_FUTURE` as MainSequence `AssetCategory` objects for the current registered tradable top-N universes.
- Updated `scripts/register_asset.py` so the shared top-N registration workflows now refresh the corresponding asset category after each spot or USDM run and include the category state in their output summaries.
- Refactored `src/data_nodes/binance_bars.py` so the Binance bar DataNode config resolves its updater universe from `asset_category_unique_identifier` instead of explicit asset UID lists.
- Updated `scripts/run_daily_trade_bars.py` so it syncs the current top-N asset category first and then builds the daily trade-bar node from that category-backed universe.
- Updated the asset-registration, markets, operations, DataNode, project-structure, README, and Astro docs to describe the new category-backed top-N universe model and the persisted asset/category state split.
- Refactored the trade-time bar path so it now accumulates bars at asset scope across files, instead of building and retaining one DataFrame per raw zip file before concatenation.
- Refactored the shared DataNode update path so it now compacts completed per-asset frames under configurable pending-frame and memory-budget thresholds instead of holding an unbounded list of asset frames until the end of the run.
- Added `BINANCE_TRADES_READ_CHUNK_ROWS`, `BINANCE_BARS_MAX_PENDING_FRAMES`, and `BINANCE_BARS_MAX_MEMORY_MB` as environment-driven controls for the new RAM-protection path.
- Refactored the shared DataNode update path again so completed asset outputs are tracked in an ordered per-asset mapping, new work is scheduled from a queue instead of all at once, and process RSS is checked before starting more assets.
- Added `BINANCE_BARS_SOFT_RSS_MB` and `BINANCE_BARS_HARD_RSS_MB` so runs can stop scheduling more assets under memory pressure or raise before an out-of-memory condition.
- Added zip-boundary memory guards in the concrete Binance bar nodes so a started raw zip is always read fully; when RSS is high, the node stops before the next zip or asset instead of interrupting the active zip midway.
- Added a commit-safe root `.env.example` with placeholder MainSequence auth fields, optional raw-file mirror configuration, and Binance bar runtime controls, and updated the setup docs to point at that tracked template instead of the local `.env`.
- Fixed the market-cap artifact loader so it now downloads the CSV when `Artifact.content` is a signed HTTP(S) URL instead of raw inline text, and added `tests/test_market_cap.py` to cover local-path, inline-text, signed-URL, and end-to-end load cases.
- Fixed the raw-file mirror resolver so it now tries a flat-by-filename path under the configured spot or USD-M prefix before trying the canonical Binance Vision nested path, which covers mirrors that store monthly and daily zip files directly under one prefix.
- Split raw-file path planning into `src/binance_raw_locations.py` and raw-file cache, mirror, download, and upload logic into `src/binance_raw_storage.py` so the bar-processing helpers are no longer the place where raw-file ingestion is orchestrated.
- Added `scripts/sync_binance_raw_files.py`, which plans Binance trade or kline raw-file locations over a date range and syncs those zip files into a local or S3-compatible mirror without running a DataNode.
- Added `BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS` so DataNode runs can be configured to fail on mirror misses instead of falling back to Binance Vision when a separate raw-file sync process is expected to own ingestion.
- Replaced the old raw-file mirror test with `tests/test_binance_raw_storage.py` and `tests/test_binance_bars_frames.py`, which now cover raw-file mirror layout resolution, local mirror sync, fallback gating, and the DataNode timestamp contract.
- Fixed the Binance bar frame builders to match the current MainSequence DataNode contract: `time_index` and `open_time` are now normalized to `datetime64[ns, UTC]` for trade bars, information bars, and kline bars, and the kline path now infers source epoch units (`s`, `ms`, `us`, `ns`) instead of truncating large timestamps with `// 1000`.
- Re-checked the current MainSequence DataNode docs and SDK validator after a local `TypeError` on `open_time`, then corrected the Binance bar payload contract: `time_index` remains `datetime64[ns, UTC]` on the index, while `open_time` is now stored as `int64` UTC epoch nanoseconds in the trade-bar, imbalance-bar, and kline outputs.
- Updated the Binance bar column metadata and `docs/data_nodes.md` to document `open_time` as `int64` UTC epoch nanoseconds instead of a datetime payload column.
- Re-ran `./.venv/bin/python -m unittest tests/test_binance_bars_frames.py` and `python3 -m py_compile src/binance_bars_support.py src/data_nodes/binance_bars.py tests/test_binance_bars_frames.py`; both passed on 2026-03-29 after the payload-contract fix.
- A direct local import of `mainsequence.tdag.data_nodes.run_operations.UpdateRunner` was still blocked on 2026-03-29 because the SDK bootstrap asserts MainSequence auth env variables before the validator path can be imported in this checkout.
- Updated `scripts/sync_binance_raw_files.py` so `--symbols` is optional. When omitted, the script now resolves the same top-N market-cap spot and USD-M perpetual universes used by the shared registration and daily trade-bar workflows.
- Changed the raw sync defaults to `--asset-class both`, `--top-n 100`, `--start-date 2018-01-01`, and `--end-date <today>`, so the raw-ingestion path can preload both spot and USD-M histories without a manual symbol list.
- Added `tests/test_sync_binance_raw_files.py` to cover the new parser defaults, explicit-symbol dual-market planning, and top-N symbol resolution with mocked market-cap and exchange-info selectors.
- Re-ran `python3 -m py_compile scripts/sync_binance_raw_files.py tests/test_sync_binance_raw_files.py`, `./.venv/bin/python -m unittest tests/test_sync_binance_raw_files.py`, `./.venv/bin/python -m unittest tests/test_binance_raw_storage.py tests/test_binance_bars_frames.py tests/test_market_cap.py tests/test_sync_binance_raw_files.py`, and a local dry run of `scripts/sync_binance_raw_files.py` with explicit `BTCUSDT`; all passed on 2026-03-29.
- Refactored the shared top-N market-cap universe resolution into `src/market_universe.py` so the registration script, raw sync script, and daily trade-bar runner all call the same library helpers instead of each fetching artifacts and exchange metadata themselves.
- Simplified the raw sync script interface again: it now defaults to trade files, kline mode defaults to `1d`, mirror writes always use the existing flat mirror key, and already-present files are always skipped instead of exposing layout and skip policy as CLI flags.
- Re-ran `python3 -m py_compile src/market_universe.py src/binance_raw_storage.py scripts/sync_binance_raw_files.py scripts/register_asset.py scripts/run_daily_trade_bars.py tests/test_sync_binance_raw_files.py tests/test_binance_raw_storage.py`, `./.venv/bin/python -m unittest tests/test_sync_binance_raw_files.py tests/test_binance_raw_storage.py`, `./.venv/bin/python -m unittest tests/test_binance_raw_storage.py tests/test_binance_bars_frames.py tests/test_market_cap.py tests/test_sync_binance_raw_files.py`, and two local dry runs of `scripts/sync_binance_raw_files.py`; all passed on 2026-03-29 after the DRY refactor and CLI simplification.
- Debugged a Binance Vision trade-zip fetch failure where a valid browser URL such as `https://data.binance.vision/data/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip` was being transformed into `https://data.binance.vision/binance/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip` by the sync script.
- Identified the cause in `src/binance_raw_locations.py`: the mirror-prefix overrides `BINANCE_RAW_FILE_SPOT_DATA_PATH` and `BINANCE_RAW_FILE_USDM_DATA_PATH` were incorrectly being reused to build the Binance Vision primary URL instead of only mirror candidate paths.
- Fixed `src/binance_raw_locations.py` and the mirrored helper path in `src/binance_bars_support.py` so primary downloads always use the canonical Binance Vision `data/spot/...` or `data/futures/um/...` path, while mirror candidates still honor deployment-specific prefixes such as `binance/spot`.
- Updated `.env.example`, `docs/operations.md`, and `docs/settings.md` to state explicitly that the raw-data prefix overrides are mirror-only and do not change the upstream Binance Vision URL.
- Added regression coverage in `tests/test_binance_raw_storage.py` and updated `tests/test_sync_binance_raw_files.py`; `./.venv/bin/python -m unittest tests/test_binance_raw_storage.py tests/test_sync_binance_raw_files.py` and `python3 -m py_compile src/binance_raw_locations.py src/binance_bars_support.py scripts/sync_binance_raw_files.py tests/test_binance_raw_storage.py tests/test_sync_binance_raw_files.py` both passed on 2026-03-30.
- Updated `scripts/sync_binance_raw_files.py` to use `from mainsequence import logger` and emit structured progress logs for resolved symbols, sync-plan preparation, per-file sync start, per-file sync completion, dry-run exits, and sync failures.
- Added a logging regression test to `tests/test_sync_binance_raw_files.py` that verifies `_sync_item(...)` logs the asset class, symbol, and completion status through the MainSequence logger, and re-ran `./.venv/bin/python -m unittest tests/test_sync_binance_raw_files.py` plus `python3 -m py_compile scripts/sync_binance_raw_files.py tests/test_sync_binance_raw_files.py`; both passed on 2026-03-30.
- Added `BINANCE_RAW_FILE_PRINT_PROGRESS` as a terminal-only progress switch in `src/binance_raw_storage.py`; when enabled, raw HTTP downloads now print line-based byte progress to `stderr` and keep the sync script JSON output clean on `stdout`.
- Added a raw-storage regression test that patches `urlopen(...)`, captures `stderr`, and verifies that the download path prints both start and completion progress lines, then re-ran `./.venv/bin/python -m unittest tests/test_binance_raw_storage.py tests/test_sync_binance_raw_files.py` and `python3 -m py_compile src/binance_raw_storage.py tests/test_binance_raw_storage.py scripts/sync_binance_raw_files.py tests/test_sync_binance_raw_files.py src/settings.py`; both passed on 2026-03-30.
- After a user-reported live sync failure for `https://data.binance.vision/data/spot/daily/trades/BTCUSDT/BTCUSDT-trades-2026-03-30.zip`, changed `scripts/sync_binance_raw_files.py` so the default end date is yesterday UTC instead of the current UTC date. On 2026-03-30 that means the default end date is now `2026-03-29`.
- Updated `_sync_item(...)` in `scripts/sync_binance_raw_files.py` to catch `MissingRawFile`, log the miss, return `status="skipped_missing"`, and continue the batch instead of aborting the full sync run when Binance has not published a requested zip yet.
- Added regressions in `tests/test_sync_binance_raw_files.py` that verify the yesterday-UTC parser default, the per-item `skipped_missing` behavior, and `main()` continuing successfully when one planned file is missing while the next file uploads.
- Re-ran `python3 -m py_compile scripts/sync_binance_raw_files.py tests/test_sync_binance_raw_files.py`, `./.venv/bin/python -m unittest tests/test_sync_binance_raw_files.py`, and `./.venv/bin/python scripts/sync_binance_raw_files.py --symbols BTCUSDT --start-date 2026-03-28 --destination-root /tmp/binance-raw --dry-run`; all passed on 2026-03-30, and the dry run confirmed `end_date=2026-03-29`.
- Added `scripts/migrate_binance_raw_mirror_layout.py`, which scans legacy flat S3 mirror keys under the configured spot and USD-M prefixes, maps each filename to the canonical nested mirror path with the shared raw-location planner, and migrates the objects with a `tqdm` progress bar.
- Simplified that migration helper again so it always removes the old flat key after the nested target exists; the CLI no longer exposes an optional `--delete-source` mode.
- Simplified that migration helper further so it now accepts no CLI arguments at all; it reads `BINANCE_RAW_FILE_MIRROR_ROOT` from the environment, processes both spot and USD-M flat keys, and then moves them into the nested layout.
- Refactored `src/binance_raw_locations.py` and the mirrored helper path in `src/binance_bars_support.py` so the canonical runtime mirror layout is now nested-only: `spot/<daily|monthly>/...` for spot and `futures/um/<daily|monthly>/...` for USD-M. Legacy flat keys are no longer part of the runtime read/write path.
- Added `tests/test_migrate_binance_raw_mirror_layout.py` plus updated raw-storage and raw-sync regressions, then re-ran `python3 -m py_compile src/binance_raw_locations.py src/binance_bars_support.py src/binance_raw_storage.py scripts/sync_binance_raw_files.py scripts/migrate_binance_raw_mirror_layout.py tests/test_binance_raw_storage.py tests/test_sync_binance_raw_files.py tests/test_migrate_binance_raw_mirror_layout.py` and `./.venv/bin/python -m unittest tests/test_binance_raw_storage.py tests/test_sync_binance_raw_files.py tests/test_migrate_binance_raw_mirror_layout.py`; both passed on 2026-04-08.

## Failed Due to Possible MainSequence Issue

- The latest MainSequence artifacts docs currently show direct `pd.read_csv(source_artifact.content)` usage, but on 2026-03-29 this repository observed `artifact.content` as a signed Google Cloud Storage URL string. Suggested improvement: document the actual `Artifact.content` contract clearly or expose an SDK helper that returns a readable file object or downloaded local path consistently.

## 2026-04-09

- Investigated a user-reported interrupted live run of `scripts/migrate_binance_raw_mirror_layout.py` that stopped around 70% progress and left legacy flat USD-M keys visible under `binance/futures/`.
- Confirmed from the shared path helpers that the migration helper still targets canonical USD-M nested keys under `binance/futures/um/...` while scanning legacy flat futures keys from `binance/futures/*.zip` when the configured runtime prefix is `binance/futures/um`.
- Updated `scripts/migrate_binance_raw_mirror_layout.py` so the migration plan is sorted deterministically and each file now emits a pre-move `processing` log line showing `source -> target` before the copy/delete attempt, followed by the final per-file status line.
- Added a regression in `tests/test_migrate_binance_raw_mirror_layout.py` that verifies the migration helper scans the legacy `binance/futures/` prefix even when `BINANCE_RAW_FILE_USDM_DATA_PATH=binance/futures/um`, plus a regression that checks the new per-file `processing` log message.
- Re-ran `python3 -m py_compile scripts/migrate_binance_raw_mirror_layout.py tests/test_migrate_binance_raw_mirror_layout.py` and `./.venv/bin/python -m unittest tests/test_migrate_binance_raw_mirror_layout.py`; both passed on 2026-04-09.
- After the user confirmed the mirror already follows the canonical nested layout, removed the now-obsolete one-off migration path: deleted `scripts/migrate_binance_raw_mirror_layout.py`, deleted `tests/test_migrate_binance_raw_mirror_layout.py`, removed the remaining legacy flat-layout helper functions from `src/binance_raw_locations.py` and `src/binance_bars_support.py`, and updated the current-state docs to assume only the canonical nested layout.
