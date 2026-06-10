from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from msm.api.assets import AssetCategoryMembership, CurrencySpot
from msm.api.derivatives import Future
from msm.data_nodes.assets.storage import AssetSnapshotsStorage

from src.assets.msm_runtime import (
    create_futures_markets_runtime,
    create_spot_markets_runtime,
    register_bars_storage_runtime,
)
from src.settings import BINANCE_MARKETS_DATA_SOURCE_UID_ENV


def _model_names(models) -> set[str]:
    return {getattr(m, "__name__", str(m)) for m in models}


class _FakeMsm:
    """Stub for the msm bootstrap boundary.

    By default no runtime exists yet, so get_runtime() raises and the helper must call
    start_engine(...). Set ``running_runtime`` to simulate an already-bootstrapped process.
    """

    def __init__(self, running_runtime=None):
        self.running_runtime = running_runtime
        self.start_engine_calls: list[dict] = []
        self.get_runtime_calls = 0

    def get_runtime(self):
        self.get_runtime_calls += 1
        if self.running_runtime is None:
            raise RuntimeError("Markets engine is not initialized.")
        return self.running_runtime

    def start_engine(self, **kwargs):
        self.start_engine_calls.append(kwargs)
        runtime = object()
        self.running_runtime = runtime
        return runtime


class MsmRuntimeBootstrapTests(unittest.TestCase):
    def test_spot_runtime_bootstraps_via_start_engine_with_currency_spot_models(self) -> None:
        fake = _FakeMsm()
        with (
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
        ):
            runtime = create_spot_markets_runtime(namespace="binance-test")

        self.assertIs(runtime, fake.running_runtime)
        self.assertEqual(len(fake.start_engine_calls), 1)
        models = _model_names(fake.start_engine_calls[0]["models"])
        self.assertTrue(_model_names(CurrencySpot.__required_tables__).issubset(models))
        self.assertIn(AssetSnapshotsStorage.__name__, models)
        self.assertEqual(fake.start_engine_calls[0]["namespace"], "binance-test")

    def test_spot_runtime_includes_category_models_when_requested(self) -> None:
        fake = _FakeMsm()
        with (
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
        ):
            create_spot_markets_runtime(include_categories=True)

        models = _model_names(fake.start_engine_calls[0]["models"])
        self.assertTrue(
            _model_names(AssetCategoryMembership.__required_tables__).issubset(models)
        )

    def test_futures_runtime_bootstraps_via_start_engine_with_future_models(self) -> None:
        fake = _FakeMsm()
        with (
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
        ):
            create_futures_markets_runtime()

        models = _model_names(fake.start_engine_calls[0]["models"])
        self.assertTrue(_model_names(Future.__required_tables__).issubset(models))
        self.assertIn(AssetSnapshotsStorage.__name__, models)

    def test_data_source_uid_is_read_from_env(self) -> None:
        fake = _FakeMsm()
        with (
            patch.dict(
                os.environ,
                {BINANCE_MARKETS_DATA_SOURCE_UID_ENV: "dynamic-source-uid"},
                clear=False,
            ),
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
        ):
            create_spot_markets_runtime(timeout=15)

        call = fake.start_engine_calls[0]
        self.assertEqual(call["data_source_uid"], "dynamic-source-uid")
        self.assertEqual(call["timeout"], 15)

    def test_existing_runtime_is_reused_without_a_second_start_engine(self) -> None:
        existing = object()
        fake = _FakeMsm(running_runtime=existing)
        with (
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
        ):
            runtime = create_spot_markets_runtime()

        # An already-initialized runtime must be reused, never re-bootstrapped with a
        # different schema config (which the startup-scoped engine would reject).
        self.assertIs(runtime, existing)
        self.assertEqual(fake.start_engine_calls, [])


class RegisterBarsStorageRuntimeTests(unittest.TestCase):
    def test_bars_bootstrap_includes_storage_table_and_spot_scope_models(self) -> None:
        from src.data_nodes.binance_bars_storage import trade_time_bars_storage

        storage = trade_time_bars_storage("1d")
        fake = _FakeMsm()
        with (
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
        ):
            register_bars_storage_runtime([storage])

        self.assertEqual(len(fake.start_engine_calls), 1)
        models = fake.start_engine_calls[0]["models"]
        names = _model_names(models)
        # the bar StorageTable itself...
        self.assertIn(storage, models)
        # ...plus the asset/category models the updater's scope resolution queries
        # (without these the runtime would be "missing models" when resolving the asset list).
        for required in (
            *CurrencySpot.__required_tables__,
            *AssetCategoryMembership.__required_tables__,
        ):
            self.assertIn(required.__name__, names)

    def test_bars_bootstrap_requires_at_least_one_storage_table(self) -> None:
        with self.assertRaises(ValueError):
            register_bars_storage_runtime([])


if __name__ == "__main__":
    unittest.main()
