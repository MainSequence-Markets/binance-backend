# Current Status

## Verified State

- The repository currently implements Binance spot, options, USD-M perpetual, USD-M delivery, and COIN-M asset registration helpers under `src/assets/`.
- The repository now also implements a Binance market-cap extractor under `src/extractors/market_cap.py`.
- The market-cap extractor now persists the latest state through MainSequence `Artifact.upload_file(...)` using a `BinanceConnectors` bucket instead of writing durable local CSV files.
- The market-cap state artifact now uses a stable logical filename per extraction size, for example `market_cap_top_100.csv`, and the extractor deletes the previous artifact with that name before uploading refreshed content.
- `src/extractors/market_cap.py` now supports loading the persisted top-N market-cap state artifact and only refreshing it from Binance when explicitly requested.
- `scripts/register_asset.py` now builds either a Binance SPOT or Binance USDM perpetual registration plan for the top-N market-cap universe.
- The Binance spot registration flow now resolves existing MainSequence assets by `unique_identifier` before registration and only sends missing currencies and spot pairs to the create endpoint.
- The Binance USDM futures registration flow now resolves existing MainSequence assets by `unique_identifier`, filters to trading perpetuals whose pairs are present in the selected top-market-cap spot universe, and only sends missing futures currencies and perpetuals to the create endpoint.
- `scripts/register_asset.py` has no dry-run gate; it always executes after printing the preview and is now the sole top-N spot/USDM registration entrypoint.
- `scripts/register_asset.py` now exits cleanly with a preview-only no-op when the filtered top-N spot or USDM futures universe is empty, instead of raising from the plan builder.
- Shared connector constants now live in `src/settings.py`, and the asset modules import from that settings module.
- Binance HTTP fetches now use `src/http_utils.py`, which builds an explicit SSL context and prefers the project venv `certifi` bundle on macOS.
- The project documentation now includes a project map, agent-contract page, structure page, settings page, and summary page under `docs/`.
- `AGENTS.md` and `.agents/skills/mainsequence-project/SKILL.md` were verified against their canonical local copies on 2026-03-29 and are now in sync.
- The latest relevant MainSequence documentation root was consulted at `https://mainsequence-sdk.github.io/mainsequence-sdk/`, including the repository-organization guidance that places formal docs under `docs/`.
- `python3 -m py_compile` succeeded for the changed Python modules.
- Import checks from `./.venv/bin/python` succeeded for `src.settings` and all refactored asset modules.
- CA-bundle resolution checks confirmed that both `python3` and `./.venv/bin/python` resolve to the project venv `certifi` bundle on this checkout.
- A live dry run of the equivalent spot top-N registration workflow on 2026-03-29 matched 9 `USDT` spot pairs with 10 currency assets.
- A local fake-client verification confirmed that the new spot registration resolution step correctly classifies existing vs missing assets and only sends the missing payloads to `batch_get_or_register_custom_assets(...)`.
- A local CSV parser verification confirmed that the market-cap artifact read path reconstructs ranked entries correctly from the stored CSV state.
- A local fake-client verification confirmed that the new USDM futures registration resolution step correctly classifies existing vs missing assets and only sends the missing futures payloads to `batch_get_or_register_custom_assets(...)`.

## In Progress

- Legacy Binance DataNode migration analysis is in progress. The old reference implementation lives in the external `MainSequenceClientSide/data-connectors` checkout, and the current task is to translate its useful data-fetch and bar-construction logic into the current config-driven MainSequence `DataNode` model before implementation starts.

## Blockers

- No live backend validation was run in this task yet.
- A live MainSequence lookup hit a `JSONDecodeError` that is most likely coming from the SDK auth-refresh path rather than from the Binance spot asset query payload itself. The current SDK logs that failure against the asset query URL, which obscures the actual failing endpoint and response body.
- The repository is still missing production DataNodes and non-scaffold dashboards, so those docs sections can only describe current status and intended workflow.
- The legacy Binance time-series nodes assume old SDK asset models such as `AssetCurrencyPair` and `AssetFutureUSDM`, while this repository now registers venue-scoped custom assets with connector-owned metadata. The DataNode migration therefore requires an asset-resolution redesign, not just a constructor update.

## Next Actions

- Refresh the project token before the next backend validation run.
- Validate whether the MainSequence JWT refresh endpoint is returning a non-JSON or empty `200` response during asset lookup, and capture the real status code, content type, and response body snippet.
- Validate the new `BinanceConnectors` bucket/artifact workflow against a logged-in MainSequence environment.
- Validate the new artifact-backed `scripts/register_asset.py` workflow for both `spot` and `usdm-future` modes against a logged-in MainSequence environment.
- Validate the new pre-registration asset lookup in the Binance spot workflow and confirm that only missing assets are created.
- Repeat focused registration checks in dedicated test namespaces before any wider rollout.
- Keep the new docs pages aligned as DataNodes, dashboards, or schedules are added.
- Decide whether the market-cap extractor should become a scheduled job or remain a manual state-refresh tool.
- Decide which Binance bar products should be migrated first: pre-aggregated klines only, or both klines and trade-derived bars in the first pass.
- Decide whether imbalance bars remain in scope for the first migration or should follow after standard time bars are working in the new SDK architecture.
