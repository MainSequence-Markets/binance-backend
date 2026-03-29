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
