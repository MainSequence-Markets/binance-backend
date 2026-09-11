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
                "mainsequence.client.metatables.TimeIndexMetaTable.get_by_uid",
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
            run_command = stack.enter_context(patch.object(setup, "_run_mainsequence_command"))
            result = setup.prepare_interpolated_prices_schema(frequency_id="1d")

        revision_contains_table.assert_not_called()
        run_command.assert_called_once()
        self.assertEqual(run_command.call_args.args[0][1], "upgrade")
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
            run_command = stack.enter_context(patch.object(setup, "_run_mainsequence_command"))
            result = setup.prepare_interpolated_prices_schema(
                frequency_id="1d",
                revision_message="dynamic prices",
            )

        self.assertEqual(run_command.call_count, 2)
        self.assertEqual(run_command.call_args_list[0].args[0][1], "revision")
        self.assertEqual(run_command.call_args_list[1].args[0][1], "upgrade")
        self.assertTrue(result.revision_created)

    def test_check_only_does_not_repair_or_run_migrations(self) -> None:
        patches = self._service_patches(
            dynamic_lookup=[(self.dynamic_storage, self.existing_dynamic)]
        )
        with ExitStack() as stack:
            entered = [stack.enter_context(patcher) for patcher in patches]
            run_command = stack.enter_context(patch.object(setup, "_run_mainsequence_command"))
            result = setup.prepare_interpolated_prices_schema(frequency_id="1d", check_only=True)

        entered[4].assert_not_called()
        run_command.assert_not_called()
        self.assertEqual(result.interpolated_table_uid, "dynamic-uid")
        self.assertFalse(result.revision_created)

    def test_check_only_reports_missing_storage_without_writes(self) -> None:
        patches = self._service_patches(dynamic_lookup=[(self.dynamic_storage, None)])
        with ExitStack() as stack:
            entered = [stack.enter_context(patcher) for patcher in patches]
            run_command = stack.enter_context(patch.object(setup, "_run_mainsequence_command"))
            with self.assertRaisesRegex(RuntimeError, "not registered"):
                setup.prepare_interpolated_prices_schema(frequency_id="1d", check_only=True)

        entered[4].assert_not_called()
        run_command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
