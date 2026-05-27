from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from msm.api.assets import AssetCategoryMembership, CurrencySpot

from src.assets.msm_runtime import create_spot_markets_runtime
from src.settings import BINANCE_MARKETS_DATA_SOURCE_UID_ENV


class MsmRuntimeTests(unittest.TestCase):
    def test_create_spot_markets_runtime_uses_currency_spot_minimum_models(self) -> None:
        expected_runtime = object()

        with patch.object(
            CurrencySpot,
            "create_schemas",
            return_value=expected_runtime,
        ) as create_schemas_mock:
            runtime = create_spot_markets_runtime(namespace="binance-test")

        self.assertIs(runtime, expected_runtime)
        create_schemas_mock.assert_called_once_with(namespace="binance-test")

    def test_create_spot_markets_runtime_can_include_category_models(self) -> None:
        with patch.object(CurrencySpot, "create_schemas") as create_schemas_mock:
            create_spot_markets_runtime(include_categories=True, timeout=30)

        create_schemas_mock.assert_called_once()
        kwargs = create_schemas_mock.call_args.kwargs
        self.assertEqual(kwargs["models"], AssetCategoryMembership.__required_tables__)
        self.assertEqual(kwargs["timeout"], 30)

    def test_create_spot_markets_runtime_uses_data_source_uid_from_env(self) -> None:
        with (
            patch.dict(
                os.environ,
                {BINANCE_MARKETS_DATA_SOURCE_UID_ENV: "dynamic-source-uid"},
                clear=False,
            ),
            patch.object(CurrencySpot, "create_schemas") as create_schemas_mock,
        ):
            create_spot_markets_runtime(timeout=15)

        create_schemas_mock.assert_called_once_with(
            data_source_uid="dynamic-source-uid",
            timeout=15,
        )


if __name__ == "__main__":
    unittest.main()
