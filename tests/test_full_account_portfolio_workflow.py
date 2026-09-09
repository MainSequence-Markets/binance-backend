from __future__ import annotations

import os
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from examples import full_account_portfolio_workflow as workflow


class FullAccountPortfolioWorkflowTests(unittest.TestCase):
    def test_command_env_does_not_inject_example_namespace(self) -> None:
        with patch.dict(os.environ, {workflow.EXAMPLE_NAMESPACE_ENV: ""}, clear=False):
            os.environ.pop(workflow.EXAMPLE_NAMESPACE_ENV, None)
            env = workflow._command_env()

        self.assertNotIn(workflow.EXAMPLE_NAMESPACE_ENV, env)

    def test_run_command_failure_includes_captured_output(self) -> None:
        completed = subprocess.CompletedProcess(
            args=["python", "-m", "example"],
            returncode=1,
            stdout="backend failure details",
        )

        with (
            patch("subprocess.run", return_value=completed),
            patch.object(workflow, "_print_kv"),
            self.assertRaisesRegex(RuntimeError, "backend failure details") as caught,
        ):
            workflow._run_command(["-m", "example"])

        message = str(caught.exception)
        self.assertIn("Exit code: 1", message)
        self.assertIn("Command:", message)

    def test_ensure_local_project_alembic_revision_chain_creates_missing_baseline(
        self,
    ) -> None:
        class FakeModel:
            __metatable_identifier__ = "binance-connectors.FakeTable"

        missing = workflow.SetupCommandError(
            returncode=1,
            command=["python", "-m", "mainsequence"],
            output="CommandError: Can't locate revision identified by '0001'",
        )
        ok = subprocess.CompletedProcess(args=["python"], returncode=0, stdout="")

        with (
            patch.object(
                workflow,
                "_run_command",
                side_effect=[missing, ok, ok],
            ) as run_command,
            patch.object(workflow, "_print_kv"),
        ):
            workflow._ensure_local_project_alembic_revision_chain([FakeModel])

        revision_args = run_command.call_args_list[1].args[0]
        self.assertIn("--rev-id", revision_args)
        self.assertIn("0001", revision_args)
        self.assertIn("--no-autogenerate", revision_args)

    def test_registered_project_tables_resolves_by_physical_name(
        self,
    ) -> None:
        class FakeModel:
            __table__ = SimpleNamespace(name="physical_table")

        with patch(
            "mainsequence.client.MetaTable.filter_by_body",
            return_value=[SimpleNamespace(uid="table-uid")],
        ) as filter_by_body:
            registered = workflow._registered_project_tables([FakeModel])

        filter_by_body.assert_called_once_with(
            physical_table_name__in=["physical_table"],
            management_mode="platform_managed",
            limit=100,
            offset=0,
        )
        self.assertEqual(registered, {"physical_table"})

    def test_registered_project_tables_ignores_missing_physical_name(
        self,
    ) -> None:
        class FakeModel:
            __table__ = SimpleNamespace(name="physical_table")

        with patch("mainsequence.client.MetaTable.filter_by_body", return_value=[]):
            registered = workflow._registered_project_tables([FakeModel])

        self.assertEqual(registered, set())

    def test_registered_project_tables_fails_on_ambiguous_physical_name(
        self,
    ) -> None:
        class FakeModel:
            __table__ = SimpleNamespace(name="physical_table")

        with (
            patch(
                "mainsequence.client.MetaTable.filter_by_body",
                return_value=[
                    SimpleNamespace(uid="table-uid-1"),
                    SimpleNamespace(uid="table-uid-2"),
                ],
            ),
            self.assertRaisesRegex(RuntimeError, "Ambiguous project MetaTable lookup"),
        ):
            workflow._registered_project_tables([FakeModel])

    def test_ensure_project_revision_exists_does_not_check_tables_when_named_revision_exists(
        self,
    ) -> None:
        class FakeModel:
            __metatable_identifier__ = "binance-connectors.FakeTable"

        with (
            patch.object(workflow, "_revision_message_exists", return_value=True),
            patch.object(workflow, "_run_command") as run_command,
            patch.object(workflow, "_print_kv"),
        ):
            workflow._ensure_project_revision_exists(
                models=[FakeModel],
                revision_message="exact example revision",
            )

        run_command.assert_not_called()

    def test_ensure_project_revision_exists_creates_exact_named_revision_when_absent(
        self,
    ) -> None:
        class FakeModel:
            __metatable_identifier__ = "binance-connectors.FakeTable"

        with (
            patch.object(workflow, "_revision_message_exists", return_value=False),
            patch.object(workflow, "_run_command") as run_command,
            patch.object(workflow, "_print_kv"),
        ):
            workflow._ensure_project_revision_exists(
                models=[FakeModel],
                revision_message="exact example revision",
            )

        revision_args = run_command.call_args.args[0]
        self.assertIn("--name", revision_args)
        self.assertIn("exact example revision", revision_args)
        self.assertIn("binance-connectors.FakeTable", revision_args)

    def test_prepare_interpolated_prices_delegates_to_shared_service(self) -> None:
        result = SimpleNamespace(
            source_table_name="source_physical_table",
            source_table_uid="source-uid",
            source_cadence="1d",
            source_cadence_repaired=False,
            revision_created=False,
            interpolated_table_name="dynamic_physical_table",
            interpolated_table_uid="dynamic-uid",
        )
        with (
            patch(
                "src.portfolios.interpolated_prices_setup.prepare_interpolated_prices_schema",
                return_value=result,
            ) as prepare,
            patch.object(workflow, "_print_section"),
            patch.object(workflow, "_print_kv"),
        ):
            workflow._prepare_interpolated_prices_schema(
                frequency_id="1d",
                revision_message="example setup",
            )

        prepare.assert_called_once_with(
            frequency_id="1d",
            revision_message="example setup",
            emit=print,
        )


if __name__ == "__main__":
    unittest.main()
