from __future__ import annotations

import importlib
import os
import unittest
from unittest.mock import patch

from msm.models import AssetTable

from src.portfolios import interpolated_prices_schema
from src.portfolios.market_cap_series import BinanceMarketCapStorage


def _asset_identifier_foreign_key_targets(storage_table: type) -> set[str]:
    return {
        foreign_key.target_fullname
        for foreign_key in storage_table.__table__.c.asset_identifier.foreign_keys
    }


class PortfolioStorageSchemaTests(unittest.TestCase):
    def test_market_cap_storage_uses_project_markets_base_identifier(self) -> None:
        self.assertEqual(
            BinanceMarketCapStorage.__markets_base_identifier__,
            "BinanceMarketCapTS",
        )
        self.assertTrue(
            BinanceMarketCapStorage.__metatable_identifier__.endswith(
                ".BinanceMarketCapTS"
            )
        )

    def test_market_cap_storage_asset_identifier_references_asset_unique_identifier(
        self,
    ) -> None:
        self.assertIn(
            f"{AssetTable.__table__.fullname}.unique_identifier",
            _asset_identifier_foreign_key_targets(BinanceMarketCapStorage),
        )

    def test_dynamic_interpolated_prices_provider_metadata_resolves_asset_fk(
        self,
    ) -> None:
        env = {
            "BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID": "bars-table-uid",
            "BINANCE_PORTFOLIO_SOURCE_CADENCE": "1d",
            "BINANCE_PORTFOLIO_UPSAMPLE_FREQUENCY": "1d",
            "BINANCE_PORTFOLIO_INTERPOLATION_RULE": "ffill",
        }
        with patch.dict(os.environ, env, clear=False):
            module = importlib.import_module(
                "src.portfolios.interpolated_prices_migration"
            )
            module = importlib.reload(module)

        table_names = [table.name for table in module._target_metadata().sorted_tables]
        self.assertIn(AssetTable.__table__.name, table_names)
        self.assertIn(
            module.DYNAMIC_INTERPOLATED_PRICES_STORAGE.__table__.name,
            table_names,
        )
        self.assertFalse(
            module._include_object(
                AssetTable.__table__,
                AssetTable.__table__.name,
                "table",
                False,
                None,
            )
        )

    def test_physical_name_lookup_fails_on_ambiguous_metatable_matches(self) -> None:
        with (
            patch(
                "mainsequence.client.metatables.TimeIndexMetaTable.filter_by_body",
                return_value=[object(), object()],
            ),
            self.assertRaisesRegex(RuntimeError, "Ambiguous TimeIndexMetaTable"),
        ):
            interpolated_prices_schema.find_time_index_meta_table_by_physical_name(
                "duplicate_table"
            )

    def test_interpolated_storage_lookup_uses_generated_physical_name(self) -> None:
        fake_storage = type(
            "FakeStorage",
            (),
            {
                "__table__": type("FakeTable", (), {"name": "physical_name"})(),
            },
        )
        fake_meta_table = object()

        with (
            patch(
                "src.portfolios.interpolated_prices_schema.configured_binance_interpolated_prices_storage",
                return_value=fake_storage,
            ),
            patch(
                "src.portfolios.interpolated_prices_schema.find_time_index_meta_table_by_physical_name",
                return_value=fake_meta_table,
            ) as find_by_physical_name,
        ):
            storage, meta_table = (
                interpolated_prices_schema.find_interpolated_prices_storage_for_source(
                    source_time_index_meta_table_uid="bars-table-uid",
                    source_cadence="1d",
                    upsample_frequency_id="1d",
                )
            )

        self.assertIs(storage, fake_storage)
        self.assertIs(meta_table, fake_meta_table)
        find_by_physical_name.assert_called_once_with("physical_name")


if __name__ == "__main__":
    unittest.main()
