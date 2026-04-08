from __future__ import annotations

import importlib.util
import io
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "migrate_binance_raw_mirror_layout.py"


def _load_script_module():
    spec = importlib.util.spec_from_file_location(
        "migrate_binance_raw_mirror_layout_for_tests",
        SCRIPT_PATH,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load script module from {SCRIPT_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class MigrateBinanceRawMirrorLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = _load_script_module()

    def test_target_relative_path_for_flat_spot_trade_uses_nested_layout(self) -> None:
        with patch.dict(
            "os.environ",
            {"BINANCE_RAW_FILE_SPOT_DATA_PATH": "binance/spot"},
            clear=False,
        ):
            target = self.script.target_relative_path_for_flat_file(
                source_kind=self.script.SPOT_SOURCE_KIND,
                source_relative_path="binance/spot/BTCUSDT-trades-2025-08.zip",
            )

        self.assertEqual(
            target,
            "binance/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
        )

    def test_target_relative_path_for_flat_usdm_trade_uses_um_nested_layout(self) -> None:
        with patch.dict(
            "os.environ",
            {"BINANCE_RAW_FILE_USDM_DATA_PATH": "binance/futures"},
            clear=False,
        ):
            target = self.script.target_relative_path_for_flat_file(
                source_kind=self.script.USDM_PERPETUAL_SOURCE_KIND,
                source_relative_path="binance/futures/PUMPUSDT-trades-2025-04.zip",
            )

        self.assertEqual(
            target,
            "binance/futures/um/monthly/trades/PUMPUSDT/PUMPUSDT-trades-2025-04.zip",
        )

    def test_target_relative_path_for_flat_kline_uses_nested_layout(self) -> None:
        with patch.dict(
            "os.environ",
            {"BINANCE_RAW_FILE_SPOT_DATA_PATH": "binance/spot"},
            clear=False,
        ):
            target = self.script.target_relative_path_for_flat_file(
                source_kind=self.script.SPOT_SOURCE_KIND,
                source_relative_path="binance/spot/BTCUSDT-1d-2025-04.zip",
            )

        self.assertEqual(
            target,
            "binance/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2025-04.zip",
        )

    def test_build_migration_plan_only_includes_direct_child_flat_keys(self) -> None:
        pages = [
            {
                "Contents": [
                    {"Key": "mirror/binance/spot/BTCUSDT-trades-2025-08.zip"},
                    {"Key": "mirror/binance/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip"},
                    {"Key": "mirror/binance/spot/not-a-zip.txt"},
                ]
            }
        ]
        fake_client = types.SimpleNamespace(
            get_paginator=lambda _: types.SimpleNamespace(
                paginate=lambda **_: iter(pages)
            )
        )
        with patch.object(self.script, "build_s3_client", return_value=fake_client), patch.dict(
            "os.environ",
            {"BINANCE_RAW_FILE_SPOT_DATA_PATH": "binance/spot"},
            clear=False,
        ):
            plan = self.script.build_migration_plan(
                mirror_root="s3://bucket/mirror",
                asset_class=self.script.SPOT_ASSET_CLASS,
            )

        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0].source_relative_path, "binance/spot/BTCUSDT-trades-2025-08.zip")
        self.assertEqual(
            plan[0].target_relative_path,
            "binance/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
        )

    def test_main_uses_env_mirror_root_and_no_cli_args(self) -> None:
        item = self.script.MigrationPlanItem(
            asset_class=self.script.SPOT_ASSET_CLASS,
            source_kind=self.script.SPOT_SOURCE_KIND,
            source_relative_path="binance/spot/BTCUSDT-trades-2025-08.zip",
            target_relative_path="binance/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
            filename="BTCUSDT-trades-2025-08.zip",
        )
        stdout = io.StringIO()
        with patch.dict(
            "os.environ",
            {"BINANCE_RAW_FILE_MIRROR_ROOT": "s3://bucket"},
            clear=False,
        ), patch.object(
            self.script,
            "build_migration_plan",
            return_value=[item],
        ) as build_plan_mock, patch.object(
            self.script,
            "_apply_migration_plan",
            return_value={"moved_files": 1, "deleted_source_files": 1, "failed_files": 0, "results": []},
        ) as apply_mock, patch("sys.stdout", stdout):
            exit_code = self.script.main([])

        summary = json.loads(stdout.getvalue())
        self.assertEqual(exit_code, 0)
        build_plan_mock.assert_called_once_with(
            mirror_root="s3://bucket",
            asset_class=self.script.BOTH_ASSET_CLASS,
        )
        apply_mock.assert_called_once_with(
            mirror_root="s3://bucket",
            plan=[item],
        )
        self.assertEqual(summary["mirror_root"], "s3://bucket")
        self.assertEqual(summary["asset_class"], self.script.BOTH_ASSET_CLASS)

    def test_main_rejects_cli_arguments(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            self.script.main(["--anything"])

        self.assertNotEqual(raised.exception.code, 0)

    def test_apply_migration_plan_moves_file_and_deletes_source(self) -> None:
        item = self.script.MigrationPlanItem(
            asset_class=self.script.SPOT_ASSET_CLASS,
            source_kind=self.script.SPOT_SOURCE_KIND,
            source_relative_path="binance/spot/BTCUSDT-trades-2025-08.zip",
            target_relative_path="binance/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
            filename="BTCUSDT-trades-2025-08.zip",
        )
        fake_client = types.SimpleNamespace(
            copy_calls=[],
            delete_calls=[],
        )

        def _copy_object(**kwargs):
            fake_client.copy_calls.append(kwargs)

        def _delete_object(**kwargs):
            fake_client.delete_calls.append(kwargs)

        fake_client.copy_object = _copy_object
        fake_client.delete_object = _delete_object

        with patch.object(self.script, "build_s3_client", return_value=fake_client), patch.object(
            self.script,
            "_object_exists",
            return_value=False,
        ), patch.object(self.script, "tqdm", side_effect=lambda iterable, **_: iterable):
            summary = self.script._apply_migration_plan(
                mirror_root="s3://bucket",
                plan=[item],
            )

        self.assertEqual(summary["moved_files"], 1)
        self.assertEqual(summary["deleted_source_files"], 1)
        self.assertEqual(summary["results"][0]["status"], "moved")
        self.assertEqual(len(fake_client.copy_calls), 1)
        self.assertEqual(len(fake_client.delete_calls), 1)

    def test_apply_migration_plan_deletes_source_when_target_already_exists(self) -> None:
        item = self.script.MigrationPlanItem(
            asset_class=self.script.SPOT_ASSET_CLASS,
            source_kind=self.script.SPOT_SOURCE_KIND,
            source_relative_path="binance/spot/BTCUSDT-trades-2025-08.zip",
            target_relative_path="binance/spot/monthly/trades/BTCUSDT/BTCUSDT-trades-2025-08.zip",
            filename="BTCUSDT-trades-2025-08.zip",
        )
        fake_client = types.SimpleNamespace(
            delete_calls=[],
        )

        def _delete_object(**kwargs):
            fake_client.delete_calls.append(kwargs)

        fake_client.delete_object = _delete_object
        fake_client.copy_object = lambda **_: self.fail("copy_object should not be called")

        with patch.object(self.script, "build_s3_client", return_value=fake_client), patch.object(
            self.script,
            "_object_exists",
            return_value=True,
        ), patch.object(self.script, "tqdm", side_effect=lambda iterable, **_: iterable):
            summary = self.script._apply_migration_plan(
                mirror_root="s3://bucket",
                plan=[item],
            )

        self.assertEqual(summary["moved_files"], 0)
        self.assertEqual(summary["skipped_existing_target_files"], 1)
        self.assertEqual(summary["deleted_source_files"], 1)
        self.assertEqual(summary["results"][0]["status"], "deleted_legacy_source")
        self.assertEqual(len(fake_client.delete_calls), 1)


if __name__ == "__main__":
    unittest.main()
