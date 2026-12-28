"""Opt-in platform check against an isolated release and an existing paper registration."""


def main():
    from binance_connectors.migrations.schema_gate import skip_if_schema_behind

    if skip_if_schema_behind("Binance lifecycle check"):
        return 0

    from binance_connectors.operations.lifecycle_check import run_platform_job

    return run_platform_job()


if __name__ == "__main__":
    raise SystemExit(main())
