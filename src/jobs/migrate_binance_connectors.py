"""Main Sequence Job: apply the binance-connectors migrations before the API rolls out.

The deployment workflow (``.mainsequence/workflows/binance-connectors-api.yaml``) runs this from the
candidate image, so the revisions it applies are the ones that image ships. A failure stops the
rollout and the previous release keeps serving.

``src.migrations:migration`` owns every table of this application, the interpolated prices among
them, so one provider applies the whole history (``src/migrations/versions/``) and registers every
table.

Not applied here:

- ``src.migrations.scopes:active_scoped_provider`` exists only while
  ``binance-connectors migrations revision`` authors a scoped revision; it is ``None`` in any other
  process. Its revisions belong to the shared history this Job applies.
- ``msm_migrations:migration``: the ms-markets schema is owned and migrated only by the ms-markets
  deployment. This Job runs against the schema that deployment has applied.
"""

from __future__ import annotations

from typing import Any

from metatables import upgrade_application

PROJECT_PROVIDER = "src.migrations:migration"


def _report(provider: str, result: dict[str, Any]) -> None:
    state = "migrated" if result["migrated"] else "already current"
    print(f"{provider}: {result['revision']} ({state}) on {result['data_source_uid']}", flush=True)


def main() -> int:
    _report(PROJECT_PROVIDER, upgrade_application(PROJECT_PROVIDER))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
