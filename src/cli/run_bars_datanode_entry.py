"""Entry point of the workflow-declared `binance-bars-update` Job: the `run-bars-datanode` CLI.

The schema gate comes first (ADR 0020 amendment): a run promoted onto a new image before the
deployment's migration Job has applied that image's revisions ends without doing any work.
"""

from __future__ import annotations

import sys

from src.migrations.schema_gate import skip_if_schema_behind

from .main import main as cli_main


def main(argv: list[str] | None = None) -> int:
    if skip_if_schema_behind("Binance bars update Job"):
        return 0

    effective_argv = ["run-bars-datanode"]
    effective_argv.extend(sys.argv[1:] if argv is None else argv)
    return cli_main(effective_argv)


if __name__ == "__main__":
    raise SystemExit(main())
