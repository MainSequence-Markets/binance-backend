from __future__ import annotations

import json

from src.operations.portfolio_jobs import execute_current_portfolio_job


def main() -> int:
    print(json.dumps(execute_current_portfolio_job(), default=str, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
