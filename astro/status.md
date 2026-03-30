# Current Status

## Verified State

- The repository currently implements Binance spot, options, USD-M perpetual, USD-M delivery, and COIN-M asset registration helpers under `src/assets/`.
- The repository now also implements a Binance market-cap extractor under `src/extractors/market_cap.py`.
- The market-cap extractor now persists the latest state through MainSequence `Artifact.upload_file(...)` using a `BinanceConnectors` bucket instead of writing durable local CSV files.
- The market-cap state artifact now uses a stable logical filename per extraction size, for example `market_cap_top_100.csv`, and the extractor deletes the previous artifact with that name before uploading refreshed content.
- `src/extractors/market_cap.py` now supports loading the persisted top-N market-cap state artifact, and if the artifact is missing it automatically rebuilds and persists it instead of failing. An explicit refresh flag still forces a rebuild from Binance.
- `src/extractors/market_cap.py` now also handles MainSequence artifact content returned as a signed HTTP(S) URL by downloading the referenced CSV before parsing it, while still accepting inline text and local file paths.
- `scripts/register_asset.py` now builds either a Binance SPOT or Binance USDM perpetual registration plan for the top-N market-cap universe.
- The Binance spot registration flow now resolves existing MainSequence assets by `unique_identifier` before registration and only sends missing currencies and spot pairs to the create endpoint.
- The Binance USDM futures registration flow now resolves existing MainSequence assets by `unique_identifier`, filters to trading perpetuals whose pairs are present in the selected top-market-cap spot universe, and only sends missing futures currencies and perpetuals to the create endpoint.
- `src/market_universe.py` now also maintains the current top-N MainSequence asset categories for the registered tradable spot and USDM perpetual universes.
- The shared top-N workflows now refresh `BINANCE__TOP_<N>_MCAP_SPOT` and `BINANCE__TOP_<N>_MCAP_USDM_FUTURE` as current-state category pointers to the resolved tradable assets.
- `scripts/register_asset.py` has no dry-run gate; it always executes after printing the preview and is now the sole top-N spot/USDM registration entrypoint.
- `scripts/register_asset.py` now exits cleanly with a preview-only no-op when the filtered top-N spot or USDM futures universe is empty, instead of raising from the plan builder.
- Shared connector constants now live in `src/settings.py`, and the asset modules import from that settings module.
- Binance HTTP fetches now use `src/http_utils.py`, which builds an explicit SSL context and prefers the project venv `certifi` bundle on macOS.
- `src/data_nodes/binance_bars.py` now implements three first-pass Binance bar DataNodes: Binance Vision kline bars, trade-derived time bars, and trade-derived imbalance bars.
- `src/binance_bars_support.py` now holds the bar-calculation and DataFrame-shaping logic, while `src/binance_raw_locations.py` and `src/binance_raw_storage.py` now hold raw-file location planning and raw-file I/O.
- The time-bar reader now accumulates raw-trade bars at asset scope across files instead of building and retaining one DataFrame per zip file before concatenation.
- The new Binance bar nodes resolve assets from the venue-specific metadata already persisted on the registered Binance assets instead of relying on legacy SDK models such as `AssetCurrencyPair` or `AssetFutureUSDM`.
- The new Binance bar nodes currently support only registered Binance spot pairs and registered Binance USD-M perpetuals.
- The new Binance bar nodes support environment-driven raw-file handling through a local cache root or a local/remote mirror root so large Binance zip files can be reused outside the default Binance Vision download path.
- The raw-file mirror lookup now tries a flat-by-filename layout under the configured spot or USD-M prefix first, then falls back to the canonical Binance Vision nested layout, before falling back to Binance Vision itself.
- Raw-file path planning now lives in `src/binance_raw_locations.py`, and raw-file cache, mirror, Binance download, and mirror-write logic now lives in `src/binance_raw_storage.py` instead of being coupled to the DataNode module.
- `scripts/sync_binance_raw_files.py` now plans Binance trade or kline raw-file locations and can sync those zip files into a local or S3-compatible mirror without running a DataNode.
- The top-N market-cap universe resolution used by `scripts/register_asset.py`, `scripts/run_daily_trade_bars.py`, and `scripts/sync_binance_raw_files.py` now lives in `src/market_universe.py` instead of being reimplemented per script.
- `scripts/sync_binance_raw_files.py` now makes `--symbols` optional; when omitted, it resolves symbols from the same top-N market-cap artifact and Binance exchange-info filters used by the shared spot and USDM workflows.
- `scripts/sync_binance_raw_files.py` now imports `logger` from `mainsequence` and emits progress logs for symbol resolution, sync-plan preparation, per-file sync start, per-file sync completion, dry-run short-circuiting, and sync failures.
- `src/binance_raw_locations.py` and the mirrored helper path in `src/binance_bars_support.py` now keep Binance Vision primary URLs on the canonical `data/spot/...` and `data/futures/um/...` paths even when `BINANCE_RAW_FILE_SPOT_DATA_PATH` or `BINANCE_RAW_FILE_USDM_DATA_PATH` is set to deployment-specific mirror prefixes.
- The raw-file sync script now defaults to `--asset-class both`, `--top-n 100`, `--start-date 2018-01-01`, and `--end-date <yesterday UTC>`, so one invocation can preload both spot and USD-M raw histories without a hand-maintained symbol list while avoiding the unpublished current-day daily zip.
- The raw-file sync script now defaults to trades, kline mode defaults to `frequency_id = 1d`, and mirror writes always use the existing flat mirror key while always skipping already-present files.
- When Binance has not published a requested raw zip yet, `scripts/sync_binance_raw_files.py` now marks that file as `skipped_missing` and continues the batch instead of aborting the full sync run.
- `src/binance_raw_storage.py` now supports `BINANCE_RAW_FILE_PRINT_PROGRESS=true`, which prints line-based raw-download progress to `stderr` using byte counts and percentages when `Content-Length` is available, while keeping the sync script JSON summary on `stdout`.
- The shared DataNode update path now compacts completed per-asset frames under configurable pending-frame and memory-budget controls, and trade-derived nodes now expose a configurable raw-trade chunk size.
- The shared update path now also tracks completed asset outputs in an ordered per-asset mapping keyed by `unique_identifier`, measures process RSS at scheduling boundaries, and can stop queuing additional assets when `BINANCE_BARS_SOFT_RSS_MB` is exceeded.
- The Binance bar nodes now re-check RSS only after each raw zip completes, so a started zip is always read fully; memory-pressure stops happen only before the next asset or next zip.
- `BINANCE_BARS_HARD_RSS_MB` now provides a hard RSS guard that raises before the node starts more work after a completed asset or zip, instead of risking an out-of-memory failure.
- `src/binance_bars_support.py` now returns `time_index` as `datetime64[ns, UTC]` on the index while storing `open_time` as `int64` UTC epoch nanoseconds for trade bars, information bars, and kline bars, matching the current MainSequence DataNode validator rule that forbids datetime payload columns.
- The kline normalizer now infers source epoch units (`s`, `ms`, `us`, `ns`) instead of dividing large integer timestamps by `1000`, so microsecond and nanosecond source timestamps are preserved exactly before the required ns upcast.
- The raw-file mirror path now also supports native `s3://bucket[/prefix]` roots through the optional `s3` extra.
- `pyproject.toml` now exposes an optional `s3` dependency extra that installs `boto3` only when S3-compatible raw-file mirrors are needed.
- The local `.env` now includes the raw-file mirror root, S3 endpoint override, raw-data prefix overrides, timeout, retry, and standard AWS credential variable names needed for an S3-compatible mirror setup.
- `.env.example` and the docs now also describe `BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS`, which lets production DataNode runs fail on mirror misses instead of falling back to Binance Vision.
- The repository root now includes a commit-safe `.env.example` with placeholder MainSequence auth values, optional raw-file mirror settings, and Binance bar runtime controls.
- `src/market_universe.py` now holds the reusable top-market-cap spot and USDM selection logic so the registration and DataNode scripts share one universe-selection path.
- `scripts/run_daily_trade_bars.py` now builds `BinanceTradeTimeBarsNode(frequency_id='1d')` for the top-10 market-cap spot or USDM universe and runs one update cycle against the registered Binance assets.
- `scripts/run_daily_trade_bars.py` now syncs the current top-N asset category and passes `asset_category_unique_identifier` into the DataNode config instead of baking explicit asset UID lists into the updater scope.
- `src/data_nodes/nodes.py` was removed; `src/data_nodes/__init__.py` is now the only package export surface for the Binance bar node and config classes.
- The project documentation now includes a project map, agent-contract page, structure page, settings page, and summary page under `docs/`.
- The DataNode, operations, settings, project-structure, index, and asset-registration docs now describe the implemented Binance bar nodes and the raw-file mirror configuration path.
- `README.md` and `docs/operations.md` now point local setup at `.env.example` instead of assuming the environment contract only exists in the untracked `.env`.
- The asset-registration, markets, operations, project-structure, README, and DataNode docs now also describe the top-N `AssetCategory` workflow and the category-backed DataNode scope contract.
- `AGENTS.md` and `.agents/skills/mainsequence-project/SKILL.md` were verified against their canonical local copies on 2026-03-29 and are now in sync.
- The latest relevant MainSequence documentation root was consulted at `https://mainsequence-sdk.github.io/mainsequence-sdk/`, including the repository-organization guidance that places formal docs under `docs/`.
- `python3 -m py_compile` succeeded for the changed Python modules.
- Import checks from `./.venv/bin/python` succeeded for `src.settings` and all refactored asset modules.
- CA-bundle resolution checks confirmed that both `python3` and `./.venv/bin/python` resolve to the project venv `certifi` bundle on this checkout.
- A live dry run of the equivalent spot top-N registration workflow on 2026-03-29 matched 9 `USDT` spot pairs with 10 currency assets.
- A local fake-client verification confirmed that the new spot registration resolution step correctly classifies existing vs missing assets and only sends the missing payloads to `batch_get_or_register_custom_assets(...)`.
- A local CSV parser verification confirmed that the market-cap artifact read path reconstructs ranked entries correctly from the stored CSV state.
- A local fake-client verification confirmed that the new USDM futures registration resolution step correctly classifies existing vs missing assets and only sends the missing futures payloads to `batch_get_or_register_custom_assets(...)`.
- `python3 -m py_compile` also succeeded for `src/binance_bars_support.py`, `src/data_nodes/binance_bars.py`, `src/data_nodes/__init__.py`, and the updated `src/settings.py`.
- `python3 -m py_compile` succeeded for the updated market-cap artifact loader and its regression test module: `src/http_utils.py`, `src/extractors/market_cap.py`, and `tests/test_market_cap.py`.
- `python3 -m unittest tests/test_market_cap.py` passed on 2026-03-29, covering local-path, inline-text, signed-URL, and end-to-end artifact-load cases for the market-cap CSV reader.
- A sourced `./.venv/bin/python` smoke check on 2026-03-29 confirmed that the trade-bar, information-bar, and kline frame builders now return `datetime64[ns, UTC]` indices, store `open_time` as `int64` UTC epoch nanoseconds, and preserve representative microsecond and nanosecond source epochs exactly on the kline path.
- The optional `s3` extra is present in `pyproject.toml`, and `boto3` is installed in the local `.venv`.
- A local configuration check confirmed that the current raw-file environment variables resolve spot objects under the configured spot prefix and USD-M objects under the configured futures prefix.
- `./.venv/bin/python -m unittest tests/test_binance_raw_storage.py tests/test_binance_bars_frames.py tests/test_market_cap.py` passed on 2026-03-29 and covers the raw-file mirror layout pathing, primary-download gate, local mirror sync path, bar timestamp normalization, and market-cap artifact parsing path.
- `./.venv/bin/python -m unittest tests/test_sync_binance_raw_files.py` passed on 2026-03-29 and covers the raw-sync parser defaults, explicit-symbol dual-market planning, and top-N symbol-resolution path with mocked market-cap and exchange-info selectors.
- `./.venv/bin/python -m unittest tests/test_sync_binance_raw_files.py` also passed on 2026-03-30 after adding MainSequence logger progress hooks and a regression test that checks asset-context logging for `_sync_item(...)`.
- `./.venv/bin/python -m unittest tests/test_sync_binance_raw_files.py` also passed on 2026-03-30 after changing the default end date to yesterday UTC and adding regressions that verify missing raw files become `skipped_missing` without aborting the whole batch.
- `./.venv/bin/python -m unittest tests/test_binance_raw_storage.py tests/test_binance_bars_frames.py tests/test_market_cap.py tests/test_sync_binance_raw_files.py` passed on 2026-03-29.
- `./.venv/bin/python -m unittest tests/test_binance_raw_storage.py tests/test_sync_binance_raw_files.py` passed on 2026-03-30 after fixing the raw-location builder so mirror-prefix overrides no longer corrupt the Binance Vision primary URL.
- `./.venv/bin/python -m unittest tests/test_binance_raw_storage.py tests/test_sync_binance_raw_files.py` also passed on 2026-03-30 after adding env-driven terminal progress output for raw downloads and a regression test that captures `stderr`.
- `python3 -m py_compile src/market_universe.py src/binance_raw_storage.py scripts/sync_binance_raw_files.py scripts/register_asset.py scripts/run_daily_trade_bars.py tests/test_sync_binance_raw_files.py tests/test_binance_raw_storage.py` passed on 2026-03-29 after the shared top-market-cap universe refactor.
- `python3 -m py_compile src/binance_raw_storage.py tests/test_binance_raw_storage.py scripts/sync_binance_raw_files.py tests/test_sync_binance_raw_files.py src/settings.py` passed on 2026-03-30 after the terminal-progress addition.
- `python3 -m py_compile src/binance_raw_locations.py src/binance_bars_support.py scripts/sync_binance_raw_files.py tests/test_binance_raw_storage.py tests/test_sync_binance_raw_files.py` passed on 2026-03-30 after the canonical-primary-url fix.
- `./.venv/bin/python -m unittest tests/test_binance_bars_frames.py` passed again on 2026-03-29 after correcting the Binance bar payload contract so `open_time` is no longer emitted as a datetime column.
- `./.venv/bin/python scripts/sync_binance_raw_files.py --data-kind trades --symbols BTCUSDT --start-date 2018-01-01 --end-date 2018-01-31 --destination-root /tmp/binance-raw --dry-run` succeeded on 2026-03-29 and produced the expected dual-market monthly trade-zip sync plan without touching the network.
- `./.venv/bin/python scripts/sync_binance_raw_files.py --symbols BTCUSDT --start-date 2018-01-01 --end-date 2018-01-31 --destination-root /tmp/binance-raw --dry-run` confirmed on 2026-03-29 that the sync script now defaults to trade files.
- `./.venv/bin/python scripts/sync_binance_raw_files.py --data-kind klines --asset-class spot --symbols BTCUSDT --start-date 2024-01-01 --end-date 2024-01-31 --destination-root /tmp/binance-raw --dry-run` confirmed on 2026-03-29 that kline mode now defaults to `frequency_id = 1d`.
- `./.venv/bin/python scripts/sync_binance_raw_files.py --symbols BTCUSDT --start-date 2026-03-28 --destination-root /tmp/binance-raw --dry-run` confirmed on 2026-03-30 that the default end date resolves to `2026-03-29`, not the current UTC date `2026-03-30`.
- A local sourced `./.venv/bin/python` check on 2026-03-30 confirmed that with `BINANCE_RAW_FILE_SPOT_DATA_PATH=binance/spot`, the trade sync path still builds `https://data.binance.vision/data/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip` as the primary URL while keeping the mirror candidates under `binance/spot/...`.

## In Progress

- No live DataNode validation is in progress. The new Binance bar nodes were implemented, but per current task scope they were not run.

## Blockers

- No live backend validation was run in this task yet.
- A live MainSequence lookup hit a `JSONDecodeError` that is most likely coming from the SDK auth-refresh path rather than from the Binance spot asset query payload itself. The current SDK logs that failure against the asset query URL, which obscures the actual failing endpoint and response body.
- The latest MainSequence artifacts docs still show `pd.read_csv(source_artifact.content)` directly, but the current SDK behavior observed in this repo can return `artifact.content` as a signed GCS URL string instead of already-open file content.
- Importing `src.data_nodes` in a Python process without MainSequence auth env variables fails during SDK bootstrap before a DataNode can be instantiated.
- Importing the SDK validator path directly without MainSequence auth env variables still fails during SDK bootstrap before `UpdateRunner.validate_data_frame(...)` can be called locally.
- The new Binance DataNode implementation has not been live-validated yet, including any first `hash_namespace(...)` run.
- The current DataNode scope does not yet cover Binance options, USD-M delivery futures, or COIN-M futures.
- No assistant-run live S3-compatible raw-file fetch was attempted after the latest sync-script changes; the current result is a code-and-test verification plus a user-reported live failure case.
- The new daily trade-bar runner script has not been live-executed yet in this task.
- A user-reported live raw sync run on 2026-03-30 hit `MissingRawFile` for `https://data.binance.vision/data/spot/daily/trades/BTCUSDT/BTCUSDT-trades-2026-03-30.zip`, which matches Binance's unpublished current-day daily trade file behavior; the code now defaults new runs to `end_date=2026-03-29` and skips missing upstream files instead of aborting the batch.
- The new no-symbol top-N mode in `scripts/sync_binance_raw_files.py` has not been live-run against Binance exchange-info and the persisted market-cap artifact in this task yet.

## Next Actions

- Refresh the project token before the next backend validation run.
- Validate whether the MainSequence JWT refresh endpoint is returning a non-JSON or empty `200` response during asset lookup, and capture the real status code, content type, and response body snippet.
- Validate the new `BinanceConnectors` bucket/artifact workflow against a logged-in MainSequence environment.
- Confirm whether the MainSequence Artifact docs should document that `artifact.content` may be a signed download URL and whether the SDK should expose a clearer helper for reading artifact payloads.
- Validate the new artifact-backed `scripts/register_asset.py` workflow for both `spot` and `usdm-future` modes against a logged-in MainSequence environment.
- Validate the new pre-registration asset lookup in the Binance spot workflow and confirm that only missing assets are created.
- Validate the new top-N `AssetCategory` refresh path for both `spot` and `usdm-future` workflows against a logged-in MainSequence environment.
- Repeat focused registration checks in dedicated test namespaces before any wider rollout.
- Keep the new docs pages aligned as DataNodes, dashboards, or schedules are added.
- Decide whether the market-cap extractor should become a scheduled job or remain a manual state-refresh tool.
- Validate a sourced-auth import and instantiation path for the new Binance bar nodes.
- Run the first isolated `hash_namespace(...)` validation for a Binance kline node when live DataNode validation is in scope again.
- Validate the trade-derived time-bar and trade-imbalance nodes on a small asset set and narrow time window before any broader backfill.
- Validate the new RSS-based stop behavior on a small namespaced run, including soft-stop partial completion and hard-stop failure after completed zip boundaries.
- Validate the native `s3://` mirror path end-to-end once live DataNode validation is in scope again.
- Validate `scripts/sync_binance_raw_files.py` end-to-end against the intended mirror root, including the flat mirror write path and the always-skip-existing behavior.
- Validate `scripts/sync_binance_raw_files.py` end-to-end against the intended mirror root after the yesterday-UTC default and `skipped_missing` path change.
- Validate the no-symbol top-N mode in `scripts/sync_binance_raw_files.py`, including the default `both` asset-class behavior and the shared market-cap artifact read path.
- Decide whether production jobs should disable DataNode fallback downloads with `BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS=false` after the separate raw-file sync step is scheduled.
- Validate the new daily trade-bar runner script for both `spot` and `usdm-future` modes in isolated namespaces before any non-namespaced run, including category-backed universe resolution.
