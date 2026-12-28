# binance-connectors

MainSequence project scaffolding for Binance integrations.

The current storage model is split by asset family:

- Binance spot is migrated to ms-markets typed assets:
  `Asset`, `CurrencySpot`, UUID-backed spot categories, and the project-owned
  `BinanceAssetCharacteristics` sidecar.
- Binance futures are migrated to ms-markets `Index` and `Future` rows, UUID-backed futures
  categories, and the same project-owned `BinanceAssetCharacteristics` sidecar.
- Binance options register as generic ms-markets `AssetTable` rows (`option` and `currency`
  asset types) with current snapshots, without a typed contract table or the Binance sidecar.

The repository also includes a Binance website-data extractor that persists the latest top-N
market-cap state as a MainSequence Artifact in the `BinanceConnectors` bucket, shared top-N
category maintenance for spot and USD-M perpetual universes, a category-only top-market-cap
futures workflow, and Binance bar DataNodes migrated to the storage-first ms-markets
asset-indexed pattern, where each dataset's schema is declared on a `PlatformTimeIndexMetaData`
StorageTable (`src/data_nodes/binance_bars_storage.py`) rather than inline on the node.

## Documentation Map

Project documentation lives under `docs/`:

- `docs/index.md`: project overview and current scope
- `docs/project/structure.md`: repository layout and major code paths
- `docs/project/settings.md`: shared settings and constant conventions
- `docs/assets/registration.md`: spot, futures, and options registration, and persisted asset metadata
- `docs/assets/markets.md`: Binance asset identity rules and the ms-markets storage model of each asset family
- `docs/assets/instruments.md`: pricing configuration details
- `docs/accounts/index.md`: Binance account registration and holdings snapshots
- `docs/api.md`: Alpaca-compatible capability API, caller authentication, credential boundary, and local serving
- `docs/data_nodes/index.md`: current DataNode implementation, supported asset metadata, and raw-file mirror workflow
- `docs/universes/index.md`: CoinLore-backed base-currency Universe lifecycle and observed market cap
- `docs/portfolios/index.md`: market-cap portfolio workflow and portfolio task notes
- `docs/operations/index.md`: local setup and validation workflow
- `docs/operations/cli.md`: CLI reference
- `docs/adr/index.md`: architecture decision records
- `docs/SUMMARY.md`: docs table of contents

## Quickstart

```bash
cp .env.example .env
mainsequence code-repository build-local-venv --path .
uv sync
mainsequence login
```

The repository now tracks a commit-safe `.env.example` with optional raw-file mirror settings and Binance bar runtime controls. MainSequence credentials are not kept in `.env`: `mainsequence login` stores the session in the operating system credential store and `mainsequence refresh-token` renews it. Keep any other real credentials (for example S3 mirror keys) only in the local `.env`.

The project runs on `mainsequence` 9, the `mainsequence-metatable` client (imported as `metatables`), and `ms-markets` 3 ([ADR 0015](docs/adr/0015-mainsequence-9-and-metatables-client.md)). Schema changes follow the MetaTables workflow ([ADR 0016](docs/adr/0016-deployment-migration-job.md)): author the revision (scoped revisions use `binance-connectors migrations revision --local`), apply it to the local runtime with `metatables --local migrations upgrade --provider src.migrations:migration`, and commit it with the code that needs it. Hosted environments are migrated only by the deployment workflow's migration Job, `src/jobs/migrate_binance_connectors.py`, which `.mainsequence/workflows/binance-connectors-api.yaml` runs before the API deploys (see `docs/operations/index.md`).

`git push` publishes a branch, and the single workflow file, `.mainsequence/workflows/binance-connectors-api.yaml`, decides what deploys: the API behind its migration Job, the manual bars Job ([ADR 0017](docs/adr/0017-single-deployment-workflow.md)), and the daily signal and portfolio Jobs that run every configuration ([ADR 0018](docs/adr/0018-workflow-declared-configuration-jobs.md)). Only the API waits for the migration: the signal and portfolio Jobs promote with every push, independently of it, so revisions stay backward compatible. `mainsequence code-repository sync` (since SDK 9.0.5) only refreshes the local dependency files (`uv lock`, `uv sync`, `uv export --locked --no-dev --no-hashes`); it does not bump, tag, commit or push.

Every workload in that file declares `reader` on the MetaTables branch, every workload that calls the Markets API also declares `reader` on the MainSequenceMarkets branch, the API declares `runner` on the signal and portfolio Jobs whose runs it starts, and each kind's dispatcher Job, which holds that kind's daily schedule, declares `runner` on the kind's Job. Markets registries (assets, categories, calendars, accounts, holdings, portfolios, signal metadata) are reached through the Markets API with ms-markets' remote row backend (ms-markets ADR 0047, `src/markets_api.py`). Table access comes from one platform Team per Environment, with Writer on the `binance-connectors` namespace and the workloads' Users as members; the workloads need nothing on `mainsequence.markets`: signal and portfolio time series live only in this repository's own instances, and the one-off `portfolio move-series` copies earlier history from the core tables (its operator needs `data_viewer` on them). An Organization admin sets it up before the first hosted migration ([ADR 0020](docs/adr/0020-workload-access-and-table-owning-team.md); see `docs/operations/index.md`, Markets API Access and Portfolio Series Cutover). `pyproject.toml` requires exactly `ms-markets` 3.4.0 and `mainsequence-metatable` 0.1.61 or later, and the branch is pushed only after the Environment's MainSequence Markets deployment runs `ms-markets` 3.4.0: account registration and every holdings sync are one call to its `POST /api/v1/account/registration/` ([ADR 0023](docs/adr/0023-one-markets-call-per-registration-and-sync.md)).

The capability API authenticates every request through the Main Sequence SDK request identity, which `create_app()` installs once and the platform launcher requires ([ADR 0019](docs/adr/0019-sdk-request-identity.md)). Hosted, the gateway forwards a platform-signed caller assertion. Locally, the API checks a direct Bearer token against `MAINSEQUENCE_ENDPOINT`, so give the API and the CLI the same backend and call it as `curl -H "Authorization: Bearer $(uv run mainsequence auth token)" http://127.0.0.1:8321/health`. See [Authentication](docs/api.md#authentication).

## Code Areas

- Spot assets: `src/assets/binance_spot.py`
- Futures ms-markets adapter: `src/assets/binance_futures_msm.py`
- Binance sidecar metadata: `src/assets/binance_asset_characteristics.py`
- Options assets: `src/assets/binance_options.py`
- USD-M futures: `src/assets/binance_usdm_futures.py`
- USD-M delivery futures: `src/assets/binance_usdm_delivery_futures.py`
- COIN-M futures: `src/assets/binance_coinm_futures.py`
- Market-cap extractor: `src/extractors/market_cap.py`
- Durable market-cap Universes: `src/universes/`
- Observed base-currency market cap: `src/data_nodes/base_currency_market_cap.py`
- Durable Universe-backed signal and portfolio configurations: `src/portfolios/configurations.py`
- Market-cap signal and canonical portfolio graph: `src/portfolios/universe_market_cap_signal.py`, `src/portfolios/execution.py`
- Signal and portfolio runs on the workflow-declared Jobs: `src/operations/portfolio_jobs.py`, `src/jobs/`
- Deployment migration Job: `src/jobs/migrate_binance_connectors.py`, gated in `.mainsequence/workflows/binance-connectors-api.yaml`
- Top-market-cap universe and asset categories: `src/market_universe.py`
- Asset-category workflows: `src/categories/`
- Packaged CLI entrypoints: `src/cli/`
- Registration workflows: `src/registration/`
- FastAPI capability surface: `api/app/`
- CLI-only bars runner: `src/cli/bars_datanode.py`
- Binance bar DataNodes: `src/data_nodes/binance_bars.py`
- Binance bar StorageTables (storage-first schema): `src/data_nodes/binance_bars_storage.py`
- Binance bar support helpers: `src/data_nodes/binance_bars_support.py`
- Raw-file location planning: `src/binance_raw_locations.py`
- Raw-file mirror and download helpers: `src/binance_raw_storage.py`
- Raw-file sync script: `scripts/sync_binance_raw_files.py`
- Shared settings: `src/settings.py`
- Repo-local MainSequence skill: `.agents/skills/mainsequence-project/SKILL.md`
- SDK-owned Main Sequence skills: `.agents/skills/mainsequence/` (refreshed offline from the installed SDK with `mainsequence code-repository update-agent-skills --path .`; the SDK no longer writes `AGENTS.md`, which holds only this repository's own instructions)
- Version-matched MetaTables client skills: `.agents/skills/metatables/` (refresh with `metatables copy-metatables-skills --path .`)
- Version-matched ms-markets skills: `.agents/skills/ms_markets/` (refresh with `msm copy-msm-skills --path .`)

The canonical top-N asset registration entrypoint is `./.venv/bin/binance-connectors register-top-market-cap-assets`, and the market-cap universe is read from the persisted MainSequence Artifact by default unless the refresh flag is used. The shared top-N workflows maintain quote-specific current-state categories such as `BINANCE__TOP_<N>_MCAP_SPOT__USDT` and `BINANCE__TOP_<N>_MCAP_USDM_FUTURE__USDT`.

For spot, that workflow now resolves or creates ms-markets currency and `CurrencySpot` rows,
returns UUID-based CLI output, and replaces the category membership with the exact migrated
spot-pair UUID set.

For USD-M futures, that workflow now resolves or creates shared settlement/margin currency
references, Binance underlying `Index` rows, and ms-markets `Future` rows, then replaces the
category membership with the exact migrated future UUID set.

The selected CodeRepository branch supplies the default dynamic-table data source. Set
`BINANCE_MARKETS_DATA_SOURCE_UID=<dynamic-table-data-source-uid>` only when intentionally overriding
that branch context for a controlled validation environment.

Single-asset registration is also exposed through the packaged CLI, for example `./.venv/bin/binance-connectors register-asset --asset-class spot --symbol BTC/USDT`. For spot and futures, that path now compares against existing ms-markets rows, detects registration conflicts before writes, and emits resolved, existing, and created UUIDs while preserving the Binance `unique_identifier` wording. Options register generic ms-markets `AssetTable` rows through the same CLI; existing rows are matched by `unique_identifier`, and only an `asset_type` mismatch is reported as a conflict.

The packaged CLI also exposes a category-only path for futures market-cap universes, for example `./.venv/bin/binance-connectors create-asset-category market-cap --asset-class usdm-future --top-n 10 --quote-asset USDT`. That path never registers assets. It resolves the Binance trading futures universe, verifies every target ms-markets `Future` asset already exists, and then replaces the category membership with the exact resolved UUID set.

The packaged CLI also owns the current DataNode update path through `./.venv/bin/binance-connectors run-bars-datanode ohlc`. That command now separates hashed DataNode configuration from runtime scope: `--frequency-id` is part of the DataNode identity, while `--asset-category` or `--ticker` select the updater scope at runtime.

Futures DataNodes are intentionally not migrated by ADR 0004. DataNode migration is tracked
separately in ADR 0003.

The bar DataNodes are implemented but were not run in this change set. They use environment-driven cache and mirror settings so large Binance raw zip files can be served from a local or remote raw-file endpoint instead of being re-downloaded from Binance Vision every time. The raw-file sync path now also exists as a separate script, so bulk Binance downloads can be handled outside the DataNode run and DataNode failures stay focused on parsing or bar construction. When `scripts/sync_binance_raw_files.py` is run without `--symbols`, it resolves the current top-N market-cap spot and USD-M perpetual universes and syncs those raw files from `2018-01-01` through yesterday UTC by default into the canonical nested mirror layout.

If the raw-file mirror is MinIO or S3-backed, enable the optional extra with `uv sync --extra s3`. The project keeps `boto3` optional so the base install does not require an S3 client when Binance Vision or plain HTTP/file mirrors are enough.

## License

binance-connectors is licensed under the PolyForm Shield License 1.0.0. See
[LICENSE](LICENSE) for the complete terms.
