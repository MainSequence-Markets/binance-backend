from __future__ import annotations

import unittest

from msm.models import AssetTable

from src.portfolios.market_cap_series import BinanceMarketCapStorage


def _asset_identifier_foreign_key_targets(storage_table: type) -> set[str]:
    return {
        foreign_key.target_fullname
        for foreign_key in storage_table.__table__.c.asset_identifier.foreign_keys
    }


class PortfolioStorageSchemaTests(unittest.TestCase):
    def test_market_cap_storage_asset_identifier_references_asset_unique_identifier(
        self,
    ) -> None:
        self.assertIn(
            f"{AssetTable.__table__.fullname}.unique_identifier",
            _asset_identifier_foreign_key_targets(BinanceMarketCapStorage),
        )


if __name__ == "__main__":
    unittest.main()
