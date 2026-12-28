"""ADR 0020 amendment: Job launchers do no work while the database schema is behind the image."""

from __future__ import annotations

import runpy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.migrations.schema_gate import (
    GATED_PROVIDERS,
    MARKETS_API_GATE,
    MIGRATION_PROVIDER,
    ProviderSchemaState,
    SchemaState,
    applied_revisions,
    code_head_revision,
    load_provider,
    markets_api_state,
    markets_api_version,
    schema_state,
    script_directory,
    skip_if_schema_behind,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
JOBS = PROJECT_ROOT / "src" / "jobs"
VERSIONS = PROJECT_ROOT / "src" / "migrations" / "versions" / "binance_connectors"
APP = "src.migrations:migration"
# The head this checkout ships: the highest-numbered revision file, so adding a revision needs no
# change here. The test below checks that Alembic agrees and that there is exactly one head.
HEAD = max(path.name.split("_", 1)[0] for path in VERSIONS.glob("[0-9][0-9][0-9][0-9]_*.py"))


def test_the_gate_reads_this_applications_history_and_waits_for_the_markets_api() -> None:
    # The dynamic InterpolatedPrices provider chains into the same version table, so one
    # provider covers every revision; the ms-markets schema is read from the Markets API's release.
    assert MIGRATION_PROVIDER == APP
    assert GATED_PROVIDERS == (APP,)


def test_the_history_ships_one_head() -> None:
    assert HEAD >= "0021"
    assert code_head_revision(script_directory(load_provider(APP))) == HEAD


@pytest.mark.parametrize(
    ("applied", "behind"),
    [
        ((), True),  # never migrated
        (("0017",), True),  # this image's revisions not applied yet
        ((HEAD,), False),  # current
        (("0099_from_a_newer_release",), False),  # database ahead: older image still runs
    ],
)
def test_provider_state_compares_database_with_code(applied, behind) -> None:
    state = schema_state([APP], markets=False, read_applied=lambda migration: applied)

    assert state.providers == (
        ProviderSchemaState(provider=APP, applied=applied, code_head=HEAD, behind=behind),
    )
    assert state.behind is behind


@pytest.mark.parametrize(
    ("deployed", "behind"),
    [("2.2.10", True), ("3.0.2", False), ("3.0.2.dev4", False), ("3.1.0", False)],
)
def test_a_behind_markets_deployment_blocks_the_run_even_when_ours_is_current(
    deployed, behind
) -> None:
    state = schema_state(
        read_applied=lambda migration: (HEAD,),
        read_markets=lambda: markets_api_state(
            read_version=lambda: deployed, required=lambda: "3.0.2"
        ),
    )

    assert [provider.provider for provider in state.providers] == [MARKETS_API_GATE, APP]
    assert [provider.behind for provider in state.providers] == [behind, False]
    assert state.behind is behind


def test_the_markets_release_is_read_from_the_markets_api_health_route() -> None:
    client = MagicMock()
    # The Markets API's own version is `version`; the ms-markets release it runs is apart.
    client.request.return_value = {
        "status": "ok",
        "service": "apps/v1",
        "version": "1.1.1",
        "ms_markets_version": "6.6.1",
    }
    with patch("msm.client.MarketsClient.from_environment", return_value=client):
        assert markets_api_version() == "6.6.1"

    client.request.assert_called_once_with("GET", "/health")


def test_a_health_route_without_the_markets_release_is_an_error() -> None:
    client = MagicMock()
    client.request.return_value = {"status": "ok", "version": "1.1.1"}
    with (
        patch("msm.client.MarketsClient.from_environment", return_value=client),
        pytest.raises(RuntimeError, match="no ms_markets_version"),
    ):
        markets_api_version()


def test_behind_schema_skips_and_names_only_the_behind_provider() -> None:
    messages: list[str] = []
    state = SchemaState(
        providers=(
            ProviderSchemaState(
                provider=MARKETS_API_GATE, applied=("3.0.2",), code_head="3.0.2", behind=False
            ),
            ProviderSchemaState(provider=APP, applied=("0017",), code_head=HEAD, behind=True),
        )
    )

    assert skip_if_schema_behind("Signal Job", read_state=lambda: state, emit=messages.append)
    assert f"{APP} at 0017, code at {HEAD}" in messages[0]
    assert MARKETS_API_GATE not in messages[0]


def test_current_schema_runs_silently() -> None:
    messages: list[str] = []
    state = SchemaState(
        providers=(ProviderSchemaState(provider=APP, applied=(HEAD,), code_head=HEAD, behind=False),)
    )

    assert not skip_if_schema_behind("Signal Job", read_state=lambda: state, emit=messages.append)
    assert messages == []


@pytest.mark.parametrize("registrations", [[], [SimpleNamespace(provisioning_status="reserved")]])
def test_unfinalized_version_table_means_no_applied_revision(registrations) -> None:
    import metatables

    with (
        patch.object(metatables.MetaTable, "filter", return_value=registrations),
        patch.object(metatables.MetaTable, "execute_operation") as execute,
    ):
        assert applied_revisions(load_provider(APP)) == ()

    # A reserved table may not physically exist yet, so it is never queried.
    execute.assert_not_called()


def test_active_version_table_is_read_with_a_governed_select() -> None:
    import metatables

    with (
        patch.object(
            metatables.MetaTable,
            "filter",
            return_value=[SimpleNamespace(provisioning_status="active")],
        ) as find,
        patch(
            "metatables.compiled_sql.v1.compile_sqlalchemy_statement", return_value="compiled"
        ) as compile_statement,
        patch.object(metatables.MetaTable, "execute_operation", return_value={}),
        patch("msm.api.base.operation_result_rows", return_value=[{"version_num": "rev"}]),
    ):
        assert applied_revisions(load_provider(APP)) == ("rev",)

    assert find.call_args.kwargs["identifier"] == "binance_connectors.alembic_version"
    statement = compile_statement.call_args.args[0]
    assert "binance_connectors__alembic_version" in str(statement)
    assert compile_statement.call_args.kwargs["operation"] == "select"


@pytest.mark.parametrize(
    ("launcher", "work"),
    [
        ("run_binance_market_cap_signal", "run_configuration_job"),
        ("run_binance_market_cap_portfolio", "run_configuration_job"),
        ("dispatch_binance_market_cap_signal", "run_dispatcher_job"),
        ("dispatch_binance_market_cap_portfolio", "run_dispatcher_job"),
    ],
)
def test_launchers_do_no_work_while_the_schema_is_behind(launcher, work) -> None:
    import importlib

    module = importlib.import_module(f"src.jobs.{launcher}")
    with (
        patch.object(module, "skip_if_schema_behind", return_value=True) as gate,
        patch.object(module, work, MagicMock()) as work_call,
    ):
        assert module.main([]) == 0

    work_call.assert_not_called()
    # Only the signal dispatcher declares no ms-markets-backend access (see the workflow file),
    # so it alone checks the MetaTables history only.
    markets_checked = gate.call_args.kwargs.get("markets", True)
    assert markets_checked is (launcher != "dispatch_binance_market_cap_signal")


def test_credential_migration_job_does_no_work_while_the_schema_is_behind() -> None:
    main = runpy.run_path(str(JOBS / "migrate_binance_credentials.py"))["main"]
    with (
        patch("src.migrations.schema_gate.skip_if_schema_behind", return_value=True),
        patch("src.assets.msm_runtime.create_api_markets_runtime", MagicMock()) as runtime,
    ):
        assert main([]) == 0

    runtime.assert_not_called()


def test_skipping_the_markets_check_leaves_only_this_applications_history() -> None:
    state = schema_state(markets=False, read_applied=lambda migration: (HEAD,))

    assert [provider.provider for provider in state.providers] == [APP]
    assert not state.behind


def test_bars_job_entry_does_no_work_while_the_schema_is_behind() -> None:
    from src.cli import main as cli_module
    from src.cli import run_bars_datanode_entry

    with (
        patch.object(run_bars_datanode_entry, "skip_if_schema_behind", return_value=True),
        patch.object(run_bars_datanode_entry, "cli_main", MagicMock()) as cli_main,
    ):
        assert run_bars_datanode_entry.main(["ohlc", "--frequency-id", "1d"]) == 0

    cli_main.assert_not_called()
    del cli_module


def test_launchers_run_their_work_when_the_schema_is_current() -> None:
    from src.jobs import run_binance_market_cap_signal as launcher

    with (
        patch.object(launcher, "skip_if_schema_behind", return_value=False),
        patch.object(launcher, "run_configuration_job", return_value={"failed": False}) as work,
    ):
        assert launcher.main(["--configuration-uid", "cfg"]) == 0

    work.assert_called_once_with("signal", ["--configuration-uid", "cfg"])


def test_the_default_readers_are_the_modules_functions_at_call_time() -> None:
    # conftest replaces applied_revisions and markets_api_version for every launcher test; the
    # gate must honour that, so its defaults are looked up when it runs, not when it was defined.
    state = schema_state()

    assert [provider.behind for provider in state.providers] == [False, False]


def test_the_schema_migration_job_is_never_gated() -> None:
    source = (JOBS / "migrate_binance_connectors.py").read_text()

    assert "skip_if_schema_behind" not in source
    for launcher in JOBS.glob("*.py"):
        if launcher.name in {"__init__.py", "migrate_binance_connectors.py"}:
            continue
        assert "skip_if_schema_behind" in launcher.read_text(), launcher.name
