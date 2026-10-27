"""Entry point of the workflow-declared `binance-market-cap-portfolio` Job (ADR 0018).

`--configuration-uid <uid>` executes one portfolio configuration. The API, the CLI and the
`binance-market-cap-portfolio-dispatcher` Job's scheduled run start these runs; the Job has no
schedule of its own.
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
