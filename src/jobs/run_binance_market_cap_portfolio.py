"""Entry point of the workflow-declared `binance-market-cap-portfolio` Job (ADR 0018).

`--configuration-uid <uid>` executes one portfolio configuration; `--scheduled` (the Job's
scheduled run) starts one run per scheduled portfolio configuration whose preflight passes.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from src.operations.portfolio_jobs import run_configuration_job


def main(argv: Sequence[str] | None = None) -> int:
    summary = run_configuration_job("portfolio", argv)
    print(json.dumps(summary, default=str, sort_keys=True))
    return 1 if summary.get("failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
