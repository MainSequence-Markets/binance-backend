from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace
import unittest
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

    def test_required_ms_markets_fk_target_tables_reads_model_foreign_keys(self) -> None:
        class FakeModel:
            __table__ = SimpleNamespace(
                foreign_keys=[
                    SimpleNamespace(
                        column=SimpleNamespace(
                            table=SimpleNamespace(name="ms_markets__asset__active_namespace")
                        )
                    ),
                    SimpleNamespace(
                        column=SimpleNamespace(
                            table=SimpleNamespace(name="binance_connectors__local")
                        )
                    ),
                ]
            )

        self.assertEqual(
            workflow._required_ms_markets_fk_target_tables([FakeModel]),
            ["ms_markets__asset__active_namespace"],
        )

    def test_assert_ms_markets_fk_targets_registered_fails_before_upgrade(self) -> None:
        class FakeModel:
            __table__ = SimpleNamespace(
                foreign_keys=[
                    SimpleNamespace(
                        column=SimpleNamespace(
                            table=SimpleNamespace(name="ms_markets__account__active_namespace")
                        )
                    )
                ]
            )

        with (
            patch.object(workflow, "_registered_physical_tables", return_value=set()),
            self.assertRaisesRegex(
                RuntimeError,
                "Project-table migration cannot run yet",
            ) as caught,
        ):
            workflow._assert_ms_markets_fk_targets_registered([FakeModel])

        self.assertIn("ms_markets__account__active_namespace", str(caught.exception))
        self.assertIn("msm.migrations:migration", str(caught.exception))

    def test_prepare_interpolated_prices_uses_runtime_bound_source_uid(self) -> None:
        fake_source_storage = type(
            "FakeSourceStorage",
            (),
            {
                "__table__": SimpleNamespace(name="source_physical_table"),
                "__cadence__": "1d",
            },
        )
        fake_dynamic_storage = type(
            "FakeDynamicStorage",
            (),
            {"__table__": SimpleNamespace(name="dynamic_physical_table")},
        )
        fake_source_meta_table = SimpleNamespace(uid="source-uid")
        fake_existing_dynamic = SimpleNamespace(uid="dynamic-uid")

        with (
            patch(
                "src.data_nodes.binance_bars_storage.trade_time_bars_storage",
                return_value=fake_source_storage,
            ),
            patch(
                "src.portfolios.prices.resolve_bars_table_uid",
                return_value="source-uid",
            ) as resolve_bars_table_uid,
            patch(
                "mainsequence.client.metatables.TimeIndexMetaTable.get_by_uid",
                return_value=fake_source_meta_table,
            ) as get_by_uid,
            patch(
                "src.portfolios.interpolated_prices_schema.repair_source_cadence_metadata",
                return_value=(fake_source_meta_table, "1d", False),
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.source_time_index_meta_table_uid",
                return_value="source-uid",
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.find_interpolated_prices_storage_for_source",
                return_value=(fake_dynamic_storage, fake_existing_dynamic),
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.dynamic_provider_env",
                return_value={},
            ),
            patch.object(workflow, "_print_section"),
            patch.object(workflow, "_print_kv"),
            patch.object(workflow, "_run_command") as run_command,
        ):
            workflow._prepare_interpolated_prices_schema(
                frequency_id="1d",
                revision_message=None,
            )

        resolve_bars_table_uid.assert_called_once_with("1d")
        get_by_uid.assert_called_once_with("source-uid")
        run_command.assert_called_once()


if __name__ == "__main__":
    unittest.main()
