from __future__ import annotations

import sys

from .main import main as cli_main


def main(argv: list[str] | None = None) -> int:
    effective_argv = ["create-asset-category"]
    effective_argv.extend(sys.argv[1:] if argv is None else argv)
    return cli_main(effective_argv)


if __name__ == "__main__":
    raise SystemExit(main())
