"""Entry point of the workflow-declared `binance-market-cap-portfolio` Job (ADR 0018).

`--configuration-uid <uid>` executes one portfolio configuration. The API, the CLI and the
`binance-market-cap-portfolio-dispatcher` Job's scheduled run start these runs; the Job has no
schedule of its own. The schema gate comes first (ADR 0020 amendment).
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from src.migrations.schema_gate import skip_if_schema_behind
from src.operations.portfolio_jobs import run_configuration_job


def main(argv: Sequence[str] | None = None) -> int:
    if skip_if_schema_behind("Binance market-cap portfolio Job"):
        return 0

    summary = run_configuration_job("portfolio", argv)
    print(json.dumps(summary, default=str, sort_keys=True))
    return 1 if summary.get("failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
