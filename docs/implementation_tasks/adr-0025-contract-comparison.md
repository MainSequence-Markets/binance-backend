# ADR 0025 — Alpaca and Binance HTTP contract comparison

## Result against Alpaca 13eac47

Each app exposes 63 paths and 80 operations. All methods and literal paths match. Comparing
parameters, request bodies and response schemas after dereferencing and removing descriptive
text, examples and titles leaves eight differences. The other 72 match under this comparison.
This compares contracts. It does not exercise exchange or platform services.

| Operations | Difference |
| --- | --- |
| `POST /v1/accounts`, `POST /v1/accounts/registration/preflight`, `PATCH /v1/accounts/{account_uid}` | Managed credentials only. No external Secret-name request. |
| `POST /v1/assets/registration/plan`, `POST /v1/assets/registration/execute` | Response properties name Binance and Binance asset IDs. |
| `POST /v1/portfolio-configurations`, `POST /v1/portfolio-configurations/provided-weights` | Daily raw feed defaults to the installation's market family. |
| `POST /v1/portfolio-rebalance-configurations` | Calendar defaults to `CRYPTO_24_7`. |

For runtime, CLI and infrastructure differences see [ADR 0025](../adr/0025-binance-connector-backend.md#implemented-differences-from-alpaca).

## CLI, tools and access

Run `uv run python scripts/compare_contracts.py /path/to/alpaca` with both checkouts
installed. Repeat with `BINANCE_CONNECTORS_ACCOUNT_FAMILY=usdm`. The comparison checks
the expanded schemas, command paths and flag names, and 13 Agent tool names after changing
the provider prefix. It does not verify help text, argument semantics or live responses.

Both CLIs have the same five top-level groups. A fresh schema removes the need for Alpaca's
`account backfill-listing-fields` and `portfolio adopt`. The `account register` and
`account update` commands omit `--api-key-secret-name` and `--secret-key-secret-name`.
The other command paths and flag names match.

| Caller or resource | Enforced boundary |
| --- | --- |
| Missing SDK identity | No public ingress. An unverified caller cannot reach a protected handler. |
| Main Sequence user | Use the verified UID. Account ownership controls definition writes, portfolio creation and configuration changes. Authenticated reads and runs follow the resource policy. |
| Requester-bound Agent | Use the verified requester. No key values, execution or weight-authoring tools. |
| Allowlisted gateway | Use the gateway and external person together. Scope lists before pagination. Hide another person's account behind a 404. |
| Other callers with Baggage | Ignore the supplied external identity. |
| API workload | Read the keyring, run portfolio and bars Jobs and view the corresponding dispatchers. |
| Dispatchers and workers | Each dispatcher starts only its worker. Workers use public bars. The workflow scopes MetaTables and Markets branch access separately from the namespace Team grant. |

The local identity, ownership, MCP, workflow and lifecycle tests use controlled callers and
exchange responses. Permissions granted by a deployed Environment require independent verification.

## Historical baseline

The tables below compare Alpaca `13eac47` with Binance `881465f` **before** the refactor.
They are the original [plan](adr-0025-binance-connector-backend.md) inventory.

| Measure | Count |
| --- | ---: |
| Alpaca paths / operations | 63 / 80 |
| Binance paths / operations | 72 / 96 |
| Present in both by method and literal path | 51 |
| [Add to Binance](#add-29-operations) | 29 |
| [Change in Binance](#change-33-common-operations) | 33 |
| [Retire from Binance](#retire-45-operations) | 45 |
| [Check behavior despite matching schemas](#check-18-other-common-operations) | 18 |

The target is 80 operations at this revision. A route count alone cannot show parity. The
[decision's register of differences](../adr/0025-binance-connector-backend.md#implemented-differences-from-alpaca)
lists the implemented exceptions and remaining release checks.

## High-impact caller changes

| Caller action | Binance before ADR 0025 | Alpaca reference |
| --- | --- | --- |
| Create a portfolio | Select a computed signal Job, existing bars, rebalance rule and quote | Supply account, definition and rule. The portfolio creates its own bars. The separate provided-weights request has its own schema. |
| Delete a portfolio | Remove the configuration | Check targets, retire the Markets portfolio, clean up dependencies and report the resulting states. Both OpenAPI success bodies are generic objects. |
| Remove access keys | Account removal can release ownership | Use remove-keys. Account deletion is a different destructive action with preflight and mandatory exact confirmation. Never translate an old remove request to deletion. |
| Synchronize | Capture holdings, poll in-memory state | Persist the operation, size targets and allocate when applicable. Distinguish skipped steps, pending weights and failure after capture. |
| Register assets | Select asset class and symbols | Supply an account and symbols. Prove a unique instrument resolution before adopting this input. |
| Start work | Binance-specific preflight and generic run results | Preflight inside the action, return typed acceptance, expose JobRun polling and history. |
| Discover resources | Provider catalogs and generic collections | Compare per-caller fields, filters, ordering, pagination, links, capabilities and environment/Agent resolution with recorded responses. |

## Selected field differences

These are top-level names only. Compare the types, enums, defaults, required flags and nested
objects even on rows with identical names. The update and rebalance model names on the Alpaca
side appear in the operations table. A dash means no difference in that column.

| Model in Binance today | Fields only in Binance | Fields only in Alpaca | Shared names with changed required status |
| --- | --- | --- | --- |
| `AccountRegistrationRequest` | `account_family`, `api_key`, `api_secret` | `credentials`, `key_request_uid` | — |
| `AccountUpdateRequest` | `api_key`, `api_secret` | `credentials`, `key_request_uid` | — |
| `AccountResponse` | `account_family`, `api_key_fingerprint`, `has_credentials`, `can_trade` | `credential_source`, `credentials_stored`, `credentials_removed`, `status`, `currency`, `equity`, `cash`, `buying_power` | — |
| `AccountSyncResult` | — | `position_set_uid`, `allocation_applied`, `lines`, `allocation_deferred` | — |
| `AssetRegistrationRequest` | `asset_class`, `attach_pricing_details` | `account_uid` | — |
| `BarConfigurationCreateRequest` | `bar_kind` | `scheduled`, `account_uid`, `asset_source`, `asset_uids`, `feed`, `adjustment` | `frequency_id required` |
| `BarConfigurationUpdateRequest` | `bar_kind` | `scheduled`, `account_uid`, `asset_source`, `asset_uids`, `feed`, `adjustment` | — |
| `BarConfigurationResponse` | `bar_kind` | `scheduled`, `account_uid`, `portfolio_configuration_uid`, `asset_source`, `asset_uids`, `feed`, `adjustment` | — |
| `PortfolioCreateRequest` | `signal_configuration_uid`, `bars_configuration_uid`, `valuation_quote_asset_uid`, `initial_nav` | `account_uid`, `signal_definition_uid`, `bars` | — |
| `PortfolioUpdateRequest` | `signal_configuration_uid`, `bars_configuration_uid`, `valuation_quote_asset_uid`, `initial_nav` | — | — |
| `RebalanceCreateRequest` | — | — | — |
| `RebalanceUpdateRequest` | — | — | — |
| `ProjectConfigurationResponse` | `provider`, `ms_markets_version`, `supported_account_families`, `supported_asset_classes`, `registered_asset_count` | `migrated_market_data_profiles`, `organization_environment_uid`, `organization_environment_name`, `agent_uid`, `has_registered_account`, `market_data_dataset_count`, `market_data_datasets` | `api_version optional` |

In particular, `environment` has the same spelling. Alpaca accepts `paper` by default and
`live` explicitly. Today's Binance request accepts only `live` and defaults to it. An omitted
environment on an Alpaca-style request cannot safely select live access. Alpaca also accepts an
external credential source that the Binance repository forbids.

## Add 29 operations

These are the missing Alpaca operations. Query names exclude path variables. A dash in the
body column means no JSON body schema was found. Type names are reference labels.

| Operation | Alpaca request body | Alpaca success | Query names |
| --- | --- | --- | --- |
| `POST /v1/accounts/{account_uid}/actions/delete/preflight` | — | `200 object` | — |
| `POST /v1/accounts/{account_uid}/actions/remove-keys` | — | `200 object` | — |
| `GET /v1/accounts/{account_uid}/orders` | — | `200 ResourceCollection` | `batch_id`, `limit`, `offset` |
| `POST /v1/accounts/{account_uid}/orders/actions/cancel` | `OrderBatchActionRequest` | `200 OrderBatchResponse` | — |
| `POST /v1/accounts/{account_uid}/orders/actions/submit` | `OrderBatchSubmitRequest` | `200 OrderBatchResponse` | — |
| `POST /v1/accounts/{account_uid}/orders/actions/submit/preflight` | `OrderBatchSubmitRequest` | `200 BulkActionPreflightResponse` | — |
| `POST /v1/accounts/{account_uid}/orders/actions/sync` | `OrderBatchActionRequest` | `200 OrderBatchResponse` | — |
| `POST /v1/accounts/actions/remove-keys` | `BulkActionRequest` | `200 object` | — |
| `POST /v1/accounts/actions/remove-keys/preflight` | `BulkActionRequest` | `200 BulkActionPreflightResponse` | — |
| `GET /v1/accounts/key-requests` | — | `200 AccountKeyRequestCollectionResponse` | — |
| `GET /v1/accounts/key-requests/{key_request_uid}` | — | `200 AccountKeyRequestResponse` | — |
| `POST /v1/accounts/key-requests/{key_request_uid}/actions/cancel` | — | `200 AccountKeyRequestResponse` | — |
| `POST /v1/market-data/bar-configurations/{configuration_uid}/actions/update` | `BarConfigurationUpdateActionRequest` | `202 BarConfigurationUpdateAcceptedResponse` | — |
| `GET /v1/market-data/datasets` | — | `200 ResourceCollection` | `limit`, `offset`, `ordering` |
| `GET /v1/market-data/datasets/{dataset_uid}` | — | `200 MarketDataDatasetResponse` | — |
| `GET /v1/market-data/datasets/{dataset_uid}/observations` | — | `200 ResourceCollection` | `asset_uid`, `asset_identifier`, `start`, `end`, `limit`, `offset`, `ordering` |
| `GET /v1/market-data/datasets/{dataset_uid}/observations/discovery` | — | `200 ResourceDiscoveryResponse` | — |
| `GET /v1/market-data/datasets/discovery` | — | `200 ResourceDiscoveryResponse` | — |
| `GET /v1/portfolio-configurations/{configuration_uid}/weights` | — | `200 SignalObservationsResponse` | `limit` |
| `POST /v1/portfolio-configurations/{configuration_uid}/weights` | `PortfolioWeightsRequest` | `201 PortfolioPublishedWeightsResponse` | — |
| `POST /v1/portfolio-configurations/provided-weights` | `ProvidedWeightsPortfolioCreateRequest` | `201 ProvidedWeightsPortfolioCreateResponse` | — |
| `GET /v1/signal-definitions` | — | `200 ResourceCollection` | `limit`, `offset`, `search`, `account_uid`, `uid` |
| `POST /v1/signal-definitions` | `SignalDefinitionCreateRequest` | `201 SignalDefinitionResponse` | — |
| `DELETE /v1/signal-definitions/{definition_uid}` | — | `200 object` | — |
| `GET /v1/signal-definitions/{definition_uid}` | — | `200 SignalDefinitionResponse` | — |
| `PATCH /v1/signal-definitions/{definition_uid}` | `SignalDefinitionUpdateRequest` | `200 SignalDefinitionResponse` | — |
| `GET /v1/signal-definitions/{definition_uid}/weights` | — | `200 SignalObservationsResponse` | `limit` |
| `POST /v1/signal-definitions/{definition_uid}/weights` | `PortfolioWeightsRequest` | `201 PublishedWeightsResponse` | — |
| `GET /v1/signal-definitions/discovery` | — | `200 ResourceDiscoveryResponse` | — |

## Change 33 common operations

The direction is from Binance to Alpaca. `+name` adds a parameter, `−name` removes one
and `~name` changes the parameter schema. “body” and “response” include differences inside
nested types. Success shows the 2xx schemas only. Comparison includes other documented statuses.

| Operation | Differences | Alpaca request body | Alpaca success |
| --- | --- | --- | --- |
| `GET /v1/accounts` | `+uid` | — | `200 ResourceCollection` |
| `POST /v1/accounts` | body, response | `AccountRegistrationRequest` | `201 AccountResponse` |
| `DELETE /v1/accounts/{account_uid}` | `+confirm` | — | `200 object` |
| `GET /v1/accounts/{account_uid}` | response | — | `200 AccountResponse` |
| `PATCH /v1/accounts/{account_uid}` | body, response | `AccountUpdateRequest` | `200 AccountResponse` |
| `POST /v1/accounts/{account_uid}/actions/refresh` | response | — | `200 AccountResponse` |
| `POST /v1/accounts/{account_uid}/actions/sync` | response | — | `200 AccountSyncOperationResponse` |
| `POST /v1/accounts/actions/capture-holdings` | body | `BulkActionRequest` | `200 object` |
| `POST /v1/accounts/actions/capture-holdings/preflight` | body | `BulkActionRequest` | `200 BulkActionPreflightResponse` |
| `POST /v1/accounts/registration/preflight` | body | `AccountRegistrationRequest` | `200 object` |
| `GET /v1/assets` | `~ordering`, `+uid` | — | `200 ResourceCollection` |
| `POST /v1/assets/registration/execute` | body, response | `AssetRegistrationRequest` | `200 AssetRegistrationExecuteResponse` |
| `POST /v1/assets/registration/operations` | body, response | `AssetRegistrationOperationStartRequest` | `202 AssetRegistrationOperationResponse` |
| `GET /v1/assets/registration/operations/{operation_uid}` | response | — | `200 AssetRegistrationOperationResponse` |
| `POST /v1/assets/registration/plan` | body, response | `AssetRegistrationRequest` | `200 AssetRegistrationDiscoveryResponse` |
| `GET /v1/market-data/bar-configurations` | `+asset_source`, `+portfolio_owned`, `+scheduled`, `+uid` | — | `200 ResourceCollection` |
| `POST /v1/market-data/bar-configurations` | body, response | `BarConfigurationCreateRequest` | `201 BarConfigurationResponse` |
| `GET /v1/market-data/bar-configurations/{configuration_uid}` | response | — | `200 BarConfigurationResponse` |
| `PATCH /v1/market-data/bar-configurations/{configuration_uid}` | body, response | `BarConfigurationUpdateRequest` | `200 BarConfigurationResponse` |
| `POST /v1/market-data/bar-configurations/{configuration_uid}/actions/resolve` | body, response | `BarConfigurationResolveRequest` | `200 BarConfigurationResolutionResponse` |
| `GET /v1/operations/{operation_uid}` | response | — | `200 AccountSyncOperationResponse` |
| `GET /v1/portfolio-configurations` | `+account_uid`, `+key`, `+signal_definition_uid`, `+uid` | — | `200 ResourceCollection` |
| `POST /v1/portfolio-configurations` | body, response | `PortfolioCreateRequest` | `201 PortfolioCreateResponse` |
| `GET /v1/portfolio-configurations/{configuration_uid}` | `+observation_limit`, response | — | `200 PortfolioConfigurationDetailResponse` |
| `PATCH /v1/portfolio-configurations/{configuration_uid}` | body, response | `PortfolioConfigurationUpdateRequest` | `200 PortfolioConfigurationResponse` |
| `POST /v1/portfolio-configurations/{configuration_uid}/actions/run` | response | — | `202 PortfolioJobRunAcceptedResponse` |
| `GET /v1/portfolio-configurations/{configuration_uid}/runs` | response | — | `200 array` |
| `GET /v1/portfolio-rebalance-configurations` | `+uid` | — | `200 ResourceCollection` |
| `POST /v1/portfolio-rebalance-configurations` | body, response | `PortfolioRebalanceConfigurationCreateRequest` | `201 PortfolioRebalanceConfigurationResponse` |
| `GET /v1/portfolio-rebalance-configurations/{configuration_uid}` | response | — | `200 PortfolioRebalanceConfigurationResponse` |
| `PATCH /v1/portfolio-rebalance-configurations/{configuration_uid}` | body, response | `PortfolioRebalanceConfigurationUpdateRequest` | `200 PortfolioRebalanceConfigurationResponse` |
| `GET /v1/project-state/capabilities` | response | — | `200 CapabilityCatalogResponse` |
| `GET /v1/project-state/configuration` | response | — | `200 ProjectConfigurationResponse` |

## Retire 45 operations

Omit these routes from the fresh installation. There is no compatibility period, conversion
endpoint or import of existing strategies. Update the monitor and examples to use asset
discovery and the common listing routes. Applications supply weights directly.

| Operation | Current Binance request body | Current Binance success |
| --- | --- | --- |
| `POST /v1/accounts/actions/remove` | `BulkActionRequest` | `200 object` |
| `POST /v1/accounts/actions/remove/preflight` | `BulkActionRequest` | `200 BulkActionPreflightResponse` |
| `GET /v1/assets/currencies` | — | `200 ResourceCollection` |
| `GET /v1/derived-universes` | — | `200 ResourceCollection` |
| `POST /v1/derived-universes` | `DerivedUniverseCreateRequest` | `201 DerivedUniverseResponse` |
| `DELETE /v1/derived-universes/{derived_universe_uid}` | — | `200 object` |
| `GET /v1/derived-universes/{derived_universe_uid}` | — | `200 DerivedUniverseResponse` |
| `PATCH /v1/derived-universes/{derived_universe_uid}` | `DerivedUniverseUpdateRequest` | `200 DerivedUniverseResponse` |
| `GET /v1/derived-universes/{derived_universe_uid}/assets` | — | `200 ResourceCollection` |
| `GET /v1/derived-universes/{derived_universe_uid}/mappings` | — | `200 array` |
| `POST /v1/derived-universes/{derived_universe_uid}/materialize` | — | `200 object` |
| `GET /v1/derived-universes/discovery` | — | `200 ResourceDiscoveryResponse` |
| `GET /v1/portfolio-configurations/{configuration_uid}/accounting` | — | `200 object` |
| `POST /v1/portfolio-configurations/{configuration_uid}/actions/preflight` | — | `200 object` |
| `GET /v1/portfolio-configurations/capabilities` | — | `200 object` |
| `GET /v1/signal-jobs` | — | `200 ResourceCollection` |
| `POST /v1/signal-jobs` | `SignalJobCreateRequest` | `201 object` |
| `DELETE /v1/signal-jobs/{configuration_uid}` | — | `200 object` |
| `GET /v1/signal-jobs/{configuration_uid}` | — | `200 object` |
| `PATCH /v1/signal-jobs/{configuration_uid}` | `SignalJobUpdateRequest` | `200 object` |
| `POST /v1/signal-jobs/{configuration_uid}/actions/pause` | — | `200 object` |
| `POST /v1/signal-jobs/{configuration_uid}/actions/reconcile` | — | `200 object` |
| `POST /v1/signal-jobs/{configuration_uid}/actions/resume` | — | `200 object` |
| `POST /v1/signal-jobs/{configuration_uid}/actions/run` | — | `202 object` |
| `GET /v1/signal-jobs/{configuration_uid}/observations` | — | `200 object` |
| `GET /v1/signal-jobs/{configuration_uid}/runs` | — | `200 array` |
| `GET /v1/signal-jobs/discovery` | — | `200 ResourceDiscoveryResponse` |
| `GET /v1/universe-sources` | — | `200 ResourceCollection` |
| `POST /v1/universe-sources` | `UniverseSourceCreateRequest` | `201 UniverseSourceResponse` |
| `DELETE /v1/universe-sources/{source_uid}` | — | `200 object` |
| `GET /v1/universe-sources/{source_uid}` | — | `200 UniverseSourceResponse` |
| `PATCH /v1/universe-sources/{source_uid}` | `UniverseSourceUpdateRequest` | `200 UniverseSourceResponse` |
| `POST /v1/universe-sources/{source_uid}/preview` | — | `200 UniverseSourcePreviewResponse` |
| `GET /v1/universe-sources/discovery` | — | `200 ResourceDiscoveryResponse` |
| `GET /v1/universes` | — | `200 ResourceCollection` |
| `POST /v1/universes` | `UniverseCreateRequest` | `201 UniverseResponse` |
| `DELETE /v1/universes/{universe_uid}` | — | `200 object` |
| `GET /v1/universes/{universe_uid}` | — | `200 UniverseResponse` |
| `PATCH /v1/universes/{universe_uid}` | `UniverseUpdateRequest` | `200 UniverseResponse` |
| `GET /v1/universes/{universe_uid}/assets` | — | `200 ResourceCollection` |
| `GET /v1/universes/discovery` | — | `200 ResourceDiscoveryResponse` |
| `POST /v1/universes/lock` | `BulkActionRequest` | `200 object` |
| `POST /v1/universes/remove` | `BulkActionRequest` | `200 object` |
| `POST /v1/universes/run` | `BulkActionRequest` | `200 object` |
| `POST /v1/universes/unlock` | `BulkActionRequest` | `200 object` |

## Check 18 other common operations

These match on the dimensions checked. Generic objects, arrays, discovery and collections
can conceal differences. Confirm error codes, authorization, response fields and side effects
with behavioral tests. In particular, verify portfolio retirement independently.

| Operation | Alpaca success |
| --- | --- |
| `GET /health` | `200 HealthResponse` |
| `GET /v1/accounts/{account_uid}/holdings` | `200 ResourceCollection` |
| `GET /v1/accounts/{account_uid}/holdings/{holdings_set_uid}` | `200 object` |
| `POST /v1/accounts/{account_uid}/holdings/actions/capture` | `200 HoldingsCaptureResponse` |
| `POST /v1/accounts/{account_uid}/holdings/actions/capture/preflight` | `200 BulkActionPreflightResponse` |
| `GET /v1/accounts/{account_uid}/holdings/discovery` | `200 ResourceDiscoveryResponse` |
| `GET /v1/accounts/{account_uid}/holdings/latest` | `200 ResourceCollection` |
| `GET /v1/accounts/{account_uid}/holdings/latest/discovery` | `200 ResourceDiscoveryResponse` |
| `GET /v1/accounts/discovery` | `200 ResourceDiscoveryResponse` |
| `GET /v1/assets/{asset_uid}` | `200 object` |
| `GET /v1/assets/discovery` | `200 ResourceDiscoveryResponse` |
| `DELETE /v1/market-data/bar-configurations/{configuration_uid}` | `200 object` |
| `GET /v1/market-data/bar-configurations/discovery` | `200 ResourceDiscoveryResponse` |
| `GET /v1/operations/job-runs/{job_run_uid}` | `200 JobRunStatusResponse` |
| `DELETE /v1/portfolio-configurations/{configuration_uid}` | `200 object` |
| `GET /v1/portfolio-configurations/discovery` | `200 ResourceDiscoveryResponse` |
| `DELETE /v1/portfolio-rebalance-configurations/{configuration_uid}` | `200 object` |
| `GET /v1/portfolio-rebalance-configurations/discovery` | `200 ResourceDiscoveryResponse` |

## Reproduce the comparison

1. Use each repository's own installed dependencies at the revisions above. Export
   `app.openapi()` from `alpaca_connectors.api.app.main` and `api.app.main` respectively.
   Import the applications locally without starting a server or calling an exchange.
2. Index each operation by uppercase method and literal path. Take the two set differences
   and the intersection. Ignore operation names and tags.
3. For each common operation, index parameters by location and name. Compare these,
   `requestBody` and `responses` independently. Resolve local schema references recursively,
   sort object keys and required-property lists, ignore examples, titles, comments and
   descriptive prose, and retain actual properties such as `description`. Keep constraints,
   defaults, discriminator mappings and status codes. Ordered schema alternatives or renamed
   discriminator references can produce a difference without changing accepted data.
4. Regenerate this report when rebasing the reference. Review runtime responses, validation,
   caller policy, CLI, Jobs, Agent and MCP independently. These counts exclude those checks.
