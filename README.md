# Binance Connectors

A Main Sequence connector for Binance accounts, instruments, public prices, holdings,
orders and analytical portfolios. An application
publishes dated weights to a registered account. Several portfolios of that account can
follow the same definition with independent rebalance rules.

The packaged application is `binance_connectors`. Its API, CLI, Jobs and requester-bound Agent
share services. Markets holds the registries and published series. Connector tables hold
encrypted keys, configurations, operation state and private engine data.

Start with an empty installation. The old market-cap strategy, Universes, shared portfolios
and historical upgrade path have been retired. Existing exchange accounts and orders stay
outside this reset.

Read [the implementation decision and differences](docs/adr/0025-binance-connector-backend.md),
[HTTP guide](docs/api.md) and [operating guide](docs/operations/index.md).

## Shared connector library

Read `GET /v1/project-state/capabilities` and use the `accounts` flags for registration, key management, bulk actions and holdings. Only Binance Spot supports agent key requests.

The [shared workflows](https://github.com/MainSequence-Markets/ms-markets-connectors/blob/v0.1.4/docs/implementation_tasks/0036_ms_markets_connectors.md#shared-workflows-in-the-012-development-series)
in `ms-markets-connectors` handle bulk registration, holdings and allocation, incremental
bar requests, portfolio creation and retirement, Job dispatch, and order replay checks.
The provider binds those workflows to its authorized client, tables, trading calendar
and valuation policies. This repository owns credential entry, encryption, native
market rules, workflow declarations and every broker order submission or cancellation.

Use `uv sync --locked` to install the tested stable release of `ms-markets-connectors` (0.1.4). Update the connector
package and both dependency files together. Reverting the application also requires its
matching lockfile. No new table migration or change to a Job path is required.

Registration and holdings sync record a dated holdings set even when both cash and positions
are zero. The latest view then shows an empty account. An incomplete report fails the
operation and leaves the previous observation intact.

The [shared connector suite](https://github.com/MainSequence-Markets/ms-markets-connectors/tree/v0.1.4/conformance) checks request identity, HTTP and MCP behavior,
Job dispatch and portfolio workflows against each installed provider. Keep tests here for
Binance decisions such as Spot and USD-M feeds, exchange permissions and 365-day annualization,
as well as migrations, workflow declarations and the venue adapter. From this checkout,
run the common suite with the provider's virtual environment and a sibling library checkout.

```sh
.venv/bin/python -I -m pytest -q -o pythonpath= ../ms-markets-connectors/conformance
```

An order batch reserves its client IDs before placement. Reuse the same batch and terms
to reconcile an interrupted response. If the broker cannot confirm a pending order,
investigate that order before taking further action. Never retry under a new ID.

## Local verification

```sh
uv sync --locked
uv run binance-connectors --help
uv run python -m pytest -q tests
uv build --wheel
```

Python 3.13 is required. The default installation selects Spot and USDT. The API defaults to
paper for registration. Account key entry uses the managed credential form. Never supply
exchange keys through environment variables, CLI arguments or chat. The local suite uses
test doubles. Release verification against isolated platform services remains separate.

To check a trusted Alpaca checkout with its own installed environment, run
`uv run python scripts/compare_contracts.py /path/to/alpaca`. The comparison checks the
HTTP contracts, CLI commands and flags, and Agent tool names against the explicit exceptions in ADR 0025.
