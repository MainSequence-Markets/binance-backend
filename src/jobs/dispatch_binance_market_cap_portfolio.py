"""Entry point of the workflow-declared `binance-market-cap-portfolio-dispatcher` Job (ADR 0018).

The dispatcher holds the portfolio Job's daily schedule. Its scheduled run carries `--scheduled`
and starts one `binance-market-cap-portfolio` run (`--configuration-uid <uid>`) per scheduled
portfolio configuration whose preflight passes, through the `runner` policy it declares on that
Job: a Job cannot declare access to itself, so the portfolio Job cannot start its own runs. The
schema gate comes first (ADR 0020 amendment).
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from src.migrations.schema_gate import skip_if_schema_behind
from src.operations.portfolio_jobs import run_dispatcher_job


def main(argv: Sequence[str] | None = None) -> int:
    if skip_if_schema_behind("Binance market-cap portfolio dispatcher"):
        return 0

    summary = run_dispatcher_job("portfolio", argv)
    print(json.dumps(summary, default=str, sort_keys=True))
    return 1 if summary.get("failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
