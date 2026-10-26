from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from msm.api.assets import AssetCategoryMembership, CurrencySpot
from msm.api.derivatives import Future
from msm.api.remote import active_remote_backend
from msm.client import LazyRemoteBackend
from msm.data_nodes.assets.storage import AssetSnapshotsStorage

from src.assets.binance_asset_characteristics import BinanceAssetCharacteristicsTable
from src.assets.msm_runtime import (
    create_futures_markets_runtime,
    create_spot_markets_runtime,
    register_bars_storage_runtime,
)
from src.settings import BINANCE_MARKETS_DATA_SOURCE_UID_ENV

MARKETS_TABLE_NAMES = {
    model.__name__
    for model in (
        *CurrencySpot.__required_tables__,
        *AssetCategoryMembership.__required_tables__,
        *Future.__required_tables__,
        AssetSnapshotsStorage,
    )
}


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
    def test_spot_runtime_selects_the_markets_api_and_attaches_only_own_tables(self) -> None:
        fake = _FakeMsm()
        with (
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
        ):
            runtime = create_spot_markets_runtime(namespace="binance-test")

        self.assertIs(runtime, fake.running_runtime)
        self.assertIsInstance(active_remote_backend(), LazyRemoteBackend)
        self.assertEqual(len(fake.start_engine_calls), 1)
        models = fake.start_engine_calls[0]["models"]
        self.assertEqual(models, [BinanceAssetCharacteristicsTable])
        self.assertFalse(_model_names(models) & MARKETS_TABLE_NAMES)
        self.assertEqual(fake.start_engine_calls[0]["namespace"], "binance-test")

    def test_spot_runtime_never_attaches_category_tables(self) -> None:
        fake = _FakeMsm()
        with (
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
        ):
            create_spot_markets_runtime(include_categories=True)

        models = _model_names(fake.start_engine_calls[0]["models"])
        self.assertFalse(models & MARKETS_TABLE_NAMES)

    def test_futures_runtime_attaches_only_own_tables(self) -> None:
        fake = _FakeMsm()
        with (
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
        ):
            create_futures_markets_runtime()

        models = fake.start_engine_calls[0]["models"]
        self.assertEqual(models, [BinanceAssetCharacteristicsTable])

    def test_a_markets_table_is_refused(self) -> None:
        fake = _FakeMsm()
        with (
            patch.dict("sys.modules", {"msm": fake}),
            patch("msm.bootstrap.get_runtime", side_effect=fake.get_runtime),
            self.assertRaisesRegex(ValueError, "Markets API"),
        ):
            create_spot_markets_runtime(models=[AssetSnapshotsStorage])
        self.assertEqual(fake.start_engine_calls, [])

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
    def test_bars_bootstrap_attaches_the_storage_table_and_the_asset_sidecar(self) -> None:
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
        # The bar StorageTable and the characteristics sidecar; the asset scope's categories,
        # memberships and assets are read through the Markets API.
        self.assertEqual(models, [storage, BinanceAssetCharacteristicsTable])

    def test_bars_bootstrap_requires_at_least_one_storage_table(self) -> None:
        with self.assertRaises(ValueError):
            register_bars_storage_runtime([])


if __name__ == "__main__":
    unittest.main()
