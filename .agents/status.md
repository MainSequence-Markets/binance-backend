# Status

## Verified

- `mainsequence project update-sdk --path .`, `mainsequence project update AGENTS.md --path .`, and `mainsequence project update_agent_skills --path .` completed on 2026-05-18.
- The CLI now exposes `create-asset-category market-cap --asset-class usdm-future`.
- The single-asset CLI now uses `--symbol` instead of `--selector`.
- The market-cap category flow excludes the quote asset itself from the candidate top-N base universe.
- The category-only futures flow verifies that all expected Main Sequence futures assets already exist before updating the category.
- Top-market-cap category identifiers are now quote-specific.
- Focused compile and unit-test validation passed:
  - `python3 -m py_compile ...`
  - `./.venv/bin/python -m unittest tests/test_cli_main.py tests/test_market_universe.py tests/test_market_cap_categories.py tests/test_bars_datanode_runner.py tests/test_asset_registration_utils.py`
- Installed help validation passed:
  - `./.venv/bin/binance-connectors create-asset-category market-cap --help`
  - `./.venv/bin/create-asset-category market-cap --help`
  - `./.venv/bin/binance-connectors register-asset --help`
  - `./.venv/bin/register-asset --help`
- ADR 0001 was added under `docs/adr/` to define the proposed `BinanceAssetCharacteristics` SimpleTable.
- ADR 0001 now keeps the proposed characteristics schema narrow and pushes market-family-specific long-tail fields into JSON string columns.

## Pending

- Live backend validation of the new category command has not been run in this checkout.
- End-to-end verification of the resulting `AssetCategory` on the platform is still pending.
- ADR 0001 is proposed only; the SimpleTable implementation and registration integration are not built yet.
- Live asset registration is currently blocked by expired Main Sequence auth in this shell.

## Known Limitations

- `python -m unittest` discovery imports `src.data_nodes`, which bootstraps the Main Sequence SDK and fails without authenticated `MAINSEQUENCE_ACCESS_TOKEN` / `MAINSEQUENCE_REFRESH_TOKEN`.
- `mkdocs build --strict` could not run because `mkdocs` is not installed in `.venv`.
- `MAINSEQUENCE_ACCESS_TOKEN` and `MAINSEQUENCE_REFRESH_TOKEN` are present in `.env`, but JWT refresh currently fails with `401`, so live backend writes cannot proceed until credentials are refreshed.
