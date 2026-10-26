"""Main Sequence Job: apply the binance-connectors migrations before the API rolls out.

The deployment workflow (``.mainsequence/workflows/binance-connectors-api.yaml``) runs this from the
candidate image, so the revisions it applies are the ones that image ships. A failure stops the
rollout and the previous release keeps serving.

The providers this repository owns share one Alembic history: package ``src``, namespace
``binance-connectors``, version table ``binance_connectors__alembic_version`` and the revisions
under ``src/migrations/versions/``. They differ only in the models whose catalog entries they
reserve and finalize. They run in this order:

1. ``src.migrations:migration`` applies every revision of that history, including the DDL of the
   revisions authored through the scoped and dynamic providers, and registers the project tables.
   Among them is the 1d trade-time bars table that step 2 is configured from, so it runs first.
2. ``src.portfolios.interpolated_prices_migration:migration`` registers the dynamic
   ``InterpolatedPrices`` storage of the 1d trade-time bars source, in the ``binance-connectors``
   namespace (``binance_connectors__interpolated_prices__<suffix>``, ms-markets ADR 0047; revisions
   0003 and 0005 created earlier copies in ``mainsequence.markets``). The storage's table name
   derives from that source's MetaTable UID and cadence, which differ per environment, and the
   provider reads them from ``BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID`` and
   ``BINANCE_PORTFOLIO_SOURCE_CADENCE`` at import. This Job reads both from the catalog after
   step 1 and sets them. The provider is skipped, and the Job still succeeds, when no committed
   revision creates this environment's table; the printed line names the table and the variables
   to author that revision locally with ``metatables --local migrations revision``.

Not applied here:

- ``src.migrations.scopes:active_scoped_provider`` exists only while
  ``binance-connectors migrations revision`` authors a scoped revision; it is ``None`` in any other
  process. Its revisions belong to the shared history that step 1 applies.
- ``msm_migrations:migration``: the ms-markets schema is owned and migrated only by the ms-markets
  deployment. This Job runs against the schema that deployment has applied.
"""

from __future__ import annotations

import os
from typing import Any

from metatables import upgrade_application
from src.portfolios.interpolated_prices_schema import DYNAMIC_MIGRATION_PROVIDER
from src.portfolios.interpolated_prices_setup import (
    plan_deployment_interpolated_prices_migration,
)

PROJECT_PROVIDER = "src.migrations:migration"


def _report(provider: str, result: dict[str, Any]) -> None:
    state = "migrated" if result["migrated"] else "already current"
    print(f"{provider}: {result['revision']} ({state}) on {result['data_source_uid']}", flush=True)


def main() -> int:
    _report(PROJECT_PROVIDER, upgrade_application(PROJECT_PROVIDER))

    plan = plan_deployment_interpolated_prices_migration()
    if plan.skip_reason is not None:
        line = f"{DYNAMIC_MIGRATION_PROVIDER}: skipped ({plan.skip_reason})"
        if plan.provider_env:
            variables = " ".join(f"{name}={value}" for name, value in plan.provider_env.items())
            line += (
                f"; author it locally with {variables} metatables --local migrations revision "
                f"--provider {DYNAMIC_MIGRATION_PROVIDER}"
            )
        print(line, flush=True)
        return 0

    # The provider module builds its storage class from these variables when it is imported.
    os.environ.update(plan.provider_env)
    _report(DYNAMIC_MIGRATION_PROVIDER, upgrade_application(DYNAMIC_MIGRATION_PROVIDER))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
