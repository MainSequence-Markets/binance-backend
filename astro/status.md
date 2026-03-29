# Current Status

## Verified State

- The repository currently implements Binance spot, options, USD-M perpetual, USD-M delivery, and COIN-M asset registration helpers under `src/assets/`.
- The repository now also implements a Binance market-cap extractor under `src/extractors/market_cap.py`.
- The market-cap extractor now persists the latest state through MainSequence `Artifact.upload_file(...)` using a `BinanceConnectors` bucket instead of writing durable local CSV files.
- The market-cap state artifact now uses a stable logical filename per extraction size, for example `market_cap_top_100.csv`, and the extractor deletes the previous artifact with that name before uploading refreshed content.
- `scripts/register_single_spot_asset.py` now builds a Binance SPOT registration plan for the top-N market-cap assets that have a `USDT` quote pair, instead of a single-pair workflow.
- `scripts/register_single_spot_asset.py` no longer has a dry-run `--execute` gate; it now always performs registration.
- Shared connector constants now live in `src/settings.py`, and the asset modules import from that settings module.
- Binance HTTP fetches now use `src/http_utils.py`, which builds an explicit SSL context and prefers the project venv `certifi` bundle on macOS.
- The project documentation now includes a project map, agent-contract page, structure page, settings page, and summary page under `docs/`.
- `AGENTS.md` and `.agents/skills/mainsequence-project/SKILL.md` were verified against their canonical local copies on 2026-03-29 and are now in sync.
- The latest relevant MainSequence documentation root was consulted at `https://mainsequence-sdk.github.io/mainsequence-sdk/`, including the repository-organization guidance that places formal docs under `docs/`.
- `python3 -m py_compile` succeeded for the changed Python modules.
- Import checks from `./.venv/bin/python` succeeded for `src.settings` and all refactored asset modules.
- CA-bundle resolution checks confirmed that both `python3` and `./.venv/bin/python` resolve to the project venv `certifi` bundle on this checkout.
- A live dry run of `scripts/register_single_spot_asset.py --top-n 10` succeeded on 2026-03-29 and matched 9 `USDT` spot pairs with 10 currency assets.

## In Progress

- No additional implementation work is in progress in this task.

## Blockers

- No live backend validation was run in this task yet.
- The repository is still missing production DataNodes and non-scaffold dashboards, so those docs sections can only describe current status and intended workflow.

## Next Actions

- Refresh the project token before the next backend validation run.
- Validate the new `BinanceConnectors` bucket/artifact workflow against a logged-in MainSequence environment.
- Repeat focused registration checks in dedicated test namespaces before any wider rollout.
- Keep the new docs pages aligned as DataNodes, dashboards, or schedules are added.
- Decide whether the market-cap extractor should become a scheduled job or remain a manual state-refresh tool.
