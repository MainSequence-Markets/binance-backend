from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from examples import full_account_portfolio_workflow as workflow


class FullAccountPortfolioWorkflowTests(unittest.TestCase):
    def test_registered_project_tables_resolves_by_physical_name(
        self,
    ) -> None:
        class FakeModel:
            __table__ = SimpleNamespace(name="physical_table")

        with patch(
            "metatables.MetaTable.filter_by_body",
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

        with patch("metatables.MetaTable.filter_by_body", return_value=[]):
            registered = workflow._registered_project_tables([FakeModel])

        self.assertEqual(registered, set())

    def test_registered_project_tables_fails_on_ambiguous_physical_name(
        self,
    ) -> None:
        class FakeModel:
            __table__ = SimpleNamespace(name="physical_table")

        with (
            patch(
                "metatables.MetaTable.filter_by_body",
                return_value=[
                    SimpleNamespace(uid="table-uid-1"),
                    SimpleNamespace(uid="table-uid-2"),
                ],
            ),
            self.assertRaisesRegex(RuntimeError, "Ambiguous project MetaTable lookup"),
        ):
            workflow._registered_project_tables([FakeModel])

    def test_missing_project_tables_point_to_local_and_deployment_migrations(self) -> None:
        class FakeModel:
            __table__ = SimpleNamespace(name="physical_table")

        with (
            patch("metatables.MetaTable.filter_by_body", return_value=[]),
            self.assertRaises(RuntimeError) as caught,
        ):
            workflow._assert_project_tables_registered([FakeModel])

        message = str(caught.exception)
        self.assertIn("physical_table", message)
        self.assertIn(
            "metatables --local migrations upgrade --provider src.migrations:migration", message
        )
        self.assertIn("deployment workflow's migration Job", message)

    def test_verify_example_schema_checks_registration_without_migrating(self) -> None:
        with (
            patch.object(workflow, "_assert_project_tables_registered") as assert_registered,
            patch.object(workflow, "_print_section"),
            patch.object(workflow, "_print_kv"),
        ):
            workflow.verify_example_schema(frequency_id="1d")

        models = assert_registered.call_args.args[0]
        self.assertEqual(
            [workflow._model_table_name(model) for model in models],
            [
                "binance_connectors__acct_spot",
                "binance_connectors__asset_char",
                "binance_connectors__mktcap_1d",
                "binance_connectors__barstrd_1d",
            ],
        )

    def test_verify_interpolated_prices_uses_check_only_service(self) -> None:
        result = SimpleNamespace(
            source_table_name="source_physical_table",
            source_table_uid="source-uid",
            source_cadence="1d",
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
            workflow._verify_interpolated_prices_schema(frequency_id="1d")

        prepare.assert_called_once_with(frequency_id="1d", check_only=True, emit=print)

    def test_example_never_runs_migration_commands(self) -> None:
        source = Path(workflow.__file__).read_text()

        self.assertNotIn("subprocess", source)
        self.assertNotIn('"upgrade"', source)
        self.assertNotIn('"revision"', source)


if __name__ == "__main__":
    unittest.main()
