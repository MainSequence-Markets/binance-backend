from __future__ import annotations

import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from src.portfolios import interpolated_prices_setup as setup


class InterpolatedPricesSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source_storage = type(
            "FakeSourceStorage",
            (),
            {
                "__table__": SimpleNamespace(name="source_physical_table"),
                "__cadence__": "1d",
            },
        )
        self.dynamic_storage = type(
            "FakeDynamicStorage",
            (),
            {"__table__": SimpleNamespace(name="dynamic_physical_table")},
        )
        self.source_meta_table = SimpleNamespace(uid="source-uid")
        self.existing_dynamic = SimpleNamespace(uid="dynamic-uid")

    def _service_patches(self, *, dynamic_lookup):
        return (
            patch(
                "src.data_nodes.binance_bars_storage.trade_time_bars_storage",
                return_value=self.source_storage,
            ),
            patch("src.assets.msm_runtime.attach_bars_runtime"),
            patch(
                "src.portfolios.prices.resolve_bars_table_uid",
                return_value="source-uid",
            ),
            patch(
                "metatables.TimeIndexMetaTable.get_by_uid",
                return_value=self.source_meta_table,
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.repair_source_cadence_metadata",
                return_value=(self.source_meta_table, "1d", False),
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.source_cadence_from_meta_table",
                return_value="1d",
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.source_time_index_meta_table_uid",
                return_value="source-uid",
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.configured_binance_interpolated_prices_storage",
                return_value=self.dynamic_storage,
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.find_interpolated_prices_storage_for_source",
                side_effect=dynamic_lookup,
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.dynamic_provider_env",
                return_value={"DYNAMIC": "1"},
            ),
        )

    def test_existing_storage_is_upgraded_and_verified(self) -> None:
        patches = self._service_patches(
            dynamic_lookup=[
                (self.dynamic_storage, self.existing_dynamic),
                (self.dynamic_storage, self.existing_dynamic),
            ]
        )
        with ExitStack() as stack:
            for patcher in patches:
                stack.enter_context(patcher)
            revision_contains_table = stack.enter_context(
                patch.object(setup, "_revision_contains_table")
            )
            select_local = stack.enter_context(patch.object(setup, "_select_local_runtime"))
            run_command = stack.enter_context(patch.object(setup, "_run_metatables_command"))
            result = setup.prepare_interpolated_prices_schema(frequency_id="1d")

        select_local.assert_called_once_with(None)
        revision_contains_table.assert_not_called()
        run_command.assert_called_once()
        self.assertEqual(run_command.call_args.args[0][:3], ["--local", "migrations", "upgrade"])
        self.assertEqual(result.interpolated_table_uid, "dynamic-uid")
        self.assertFalse(result.revision_created)

    def test_missing_storage_creates_revision_before_upgrade(self) -> None:
        patches = self._service_patches(
            dynamic_lookup=[
                (self.dynamic_storage, None),
                (self.dynamic_storage, self.existing_dynamic),
            ]
        )
        with ExitStack() as stack:
            for patcher in patches:
                stack.enter_context(patcher)
            stack.enter_context(patch.object(setup, "_revision_contains_table", return_value=False))
            stack.enter_context(patch.object(setup, "_select_local_runtime"))
            run_command = stack.enter_context(patch.object(setup, "_run_metatables_command"))
            result = setup.prepare_interpolated_prices_schema(
                frequency_id="1d",
                revision_message="dynamic prices",
            )

        self.assertEqual(run_command.call_count, 2)
        self.assertEqual(
            run_command.call_args_list[0].args[0][:3], ["--local", "migrations", "revision"]
        )
        self.assertEqual(
            run_command.call_args_list[1].args[0][:3], ["--local", "migrations", "upgrade"]
        )
        self.assertTrue(result.revision_created)

    def test_check_only_does_not_repair_or_run_migrations(self) -> None:
        patches = self._service_patches(
            dynamic_lookup=[(self.dynamic_storage, self.existing_dynamic)]
        )
        with ExitStack() as stack:
            entered = [stack.enter_context(patcher) for patcher in patches]
            select_local = stack.enter_context(patch.object(setup, "_select_local_runtime"))
            run_command = stack.enter_context(patch.object(setup, "_run_metatables_command"))
            result = setup.prepare_interpolated_prices_schema(frequency_id="1d", check_only=True)

        entered[4].assert_not_called()
        select_local.assert_not_called()
        run_command.assert_not_called()
        self.assertEqual(result.interpolated_table_uid, "dynamic-uid")
        self.assertFalse(result.revision_created)

    def test_check_only_reports_missing_storage_without_writes(self) -> None:
        patches = self._service_patches(dynamic_lookup=[(self.dynamic_storage, None)])
        with ExitStack() as stack:
            entered = [stack.enter_context(patcher) for patcher in patches]
            run_command = stack.enter_context(patch.object(setup, "_run_metatables_command"))
            with self.assertRaisesRegex(RuntimeError, "deployment workflow's migration Job"):
                setup.prepare_interpolated_prices_schema(frequency_id="1d", check_only=True)

        entered[4].assert_not_called()
        run_command.assert_not_called()

    def test_preparation_refuses_an_api_that_is_not_in_local_mode(self) -> None:
        with (
            patch(
                "metatables.configure_local_client",
                autospec=True,
                return_value="http://127.0.0.1:18473",
            ),
            patch("metatables.get_runtime_status", return_value={"local_mode": False}),
            patch.object(setup, "_run_metatables_command") as run_command,
            self.assertRaisesRegex(RuntimeError, "not running in Local mode"),
        ):
            setup.prepare_interpolated_prices_schema(frequency_id="1d")

        run_command.assert_not_called()

    def test_select_local_runtime_uses_the_laptops_local_api(self) -> None:
        # autospec keeps the installed signature: since MetaTables 0.1.19 the client reads the
        # laptop's one local API from server.json and takes no project argument.
        emitted: list[str] = []
        with (
            patch(
                "metatables.configure_local_client",
                autospec=True,
                return_value="http://127.0.0.1:18473",
            ) as configure,
            patch("metatables.get_runtime_status", return_value={"local_mode": True}),
        ):
            url = setup._select_local_runtime(emitted.append)

        configure.assert_called_once_with()
        self.assertEqual(url, "http://127.0.0.1:18473")
        self.assertEqual(emitted, ["Local MetaTables runtime: http://127.0.0.1:18473"])


class DeploymentInterpolatedPricesPlanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source_storage = type(
            "FakeSourceStorage",
            (),
            {"__table__": SimpleNamespace(name="binance_connectors__barstrd_1d")},
        )
        self.dynamic_storage = type(
            "FakeDynamicStorage",
            (),
            {"__table__": SimpleNamespace(name="ms_markets__interpolated_prices__t_abc")},
        )

    def _plan(self, *, source_meta_table, cadence="1d", revision_exists=True):
        cadence_patch = (
            patch(
                "src.portfolios.interpolated_prices_schema.source_cadence_from_meta_table",
                side_effect=RuntimeError("missing cadence"),
            )
            if cadence is None
            else patch(
                "src.portfolios.interpolated_prices_schema.source_cadence_from_meta_table",
                return_value=cadence,
            )
        )
        with (
            patch(
                "src.data_nodes.binance_bars_storage.trade_time_bars_storage",
                return_value=self.source_storage,
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.find_time_index_meta_table_by_physical_name",
                return_value=source_meta_table,
            ) as lookup,
            cadence_patch,
            patch(
                "src.portfolios.interpolated_prices_schema.configured_binance_interpolated_prices_storage",
                return_value=self.dynamic_storage,
            ),
            patch.object(setup, "_revision_contains_table", return_value=revision_exists),
        ):
            plan = setup.plan_deployment_interpolated_prices_migration()
        lookup.assert_called_once_with("binance_connectors__barstrd_1d")
        return plan

    def test_plan_configures_the_provider_when_a_revision_creates_the_table(self) -> None:
        plan = self._plan(source_meta_table=SimpleNamespace(uid="source-uid"))

        self.assertIsNone(plan.skip_reason)
        self.assertEqual(plan.table_name, "ms_markets__interpolated_prices__t_abc")
        self.assertEqual(
            plan.provider_env,
            {
                "BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID": "source-uid",
                "BINANCE_PORTFOLIO_SOURCE_CADENCE": "1d",
                "BINANCE_PORTFOLIO_UPSAMPLE_FREQUENCY": "1d",
                "BINANCE_PORTFOLIO_INTERPOLATION_RULE": "ffill",
            },
        )

    def test_plan_skips_without_a_revision_but_keeps_the_authoring_environment(self) -> None:
        plan = self._plan(
            source_meta_table=SimpleNamespace(uid="source-uid"), revision_exists=False
        )

        self.assertEqual(
            plan.skip_reason,
            "no committed revision creates ms_markets__interpolated_prices__t_abc",
        )
        self.assertEqual(
            plan.provider_env["BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID"], "source-uid"
        )

    def test_plan_skips_when_the_source_bars_table_is_not_registered(self) -> None:
        plan = self._plan(source_meta_table=None)

        self.assertEqual(
            plan.skip_reason, "source bars table binance_connectors__barstrd_1d is not registered"
        )
        self.assertEqual(plan.provider_env, {})

    def test_plan_skips_when_the_source_has_no_cadence(self) -> None:
        plan = self._plan(source_meta_table=SimpleNamespace(uid="source-uid"), cadence=None)

        self.assertEqual(
            plan.skip_reason,
            "source bars table binance_connectors__barstrd_1d has no cadence metadata",
        )


if __name__ == "__main__":
    unittest.main()
