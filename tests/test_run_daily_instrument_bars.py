from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from binance_connectors.cli.bars import parse_tickers

os.environ.setdefault("MAINSEQUENCE_ACCESS_TOKEN", "dummy")
os.environ.setdefault("MAINSEQUENCE_REFRESH_TOKEN", "dummy")
os.environ["MAIN_SEQUENCE_PROJECT_ID"] = "INVALID"
os.environ.setdefault("TDAG_ROOT_PATH", "/tmp")
os.environ.setdefault("LOGGER_FILE_PATH", "/dev/stdout")

from binance_connectors.market_data.binance_bars import (
    BinanceInstrumentBarsConfig,
    BinanceInstrumentBarsNode,
)
from binance_connectors.market_data.binance_bars_support import BinanceBarAssetBinding
from binance_connectors.market_data.storage import storage_for


class RunDailyInstrumentBarsTests(unittest.TestCase):
    def test_parse_tickers_dedupes_and_normalizes(self) -> None:
        self.assertEqual(parse_tickers(" nvda,MSFT,nvda "), ["NVDA", "MSFT"])

    def test_identifier_is_shared_between_asset_and_account_holdings_scopes(self) -> None:
        ticker_config = BinanceInstrumentBarsConfig(
            frequency_id="1d",
            feed="spot",
            adjustment="raw",
            asset_source="assets",
            asset_list=["BBG000BBJQV0"],
        )
        holdings_config = BinanceInstrumentBarsConfig(
            frequency_id="1d",
            feed="spot",
            adjustment="raw",
            asset_source="account_holdings",
            account_uid="11111111-1111-4111-8111-111111111111",
        )
        ticker_storage = storage_for(
            ticker_config.frequency_id, ticker_config.feed, ticker_config.adjustment
        )
        holdings_storage = storage_for(
            holdings_config.frequency_id, holdings_config.feed, holdings_config.adjustment
        )
        self.assertIs(ticker_storage, holdings_storage)

    def test_public_daily_bars_need_no_account_credentials(self):
        from binance_connectors.venue import MarketDataClient

        node = object.__new__(BinanceInstrumentBarsNode)
        node._historical_client = None
        assert type(node._get_historical_client()) is MarketDataClient

    def test_daily_update_requests_only_finalized_periods(self) -> None:
        identifier = "BINANCE::11111111-1111-4111-8111-111111111111"
        node = object.__new__(BinanceInstrumentBarsNode)
        node.config = SimpleNamespace(frequency_id="1d", feed="spot", adjustment="raw")
        node._historical_client = object()
        node._asset_bindings = [
            BinanceBarAssetBinding(
                asset=object(),
                unique_identifier=identifier,
                binance_symbol="AAPL",
            )
        ]
        offset_start = pd.Timestamp("2026-09-01T00:00:00Z").to_pydatetime()

        with (
            patch.object(BinanceInstrumentBarsNode, "get_offset_start", return_value=offset_start),
            patch.object(
                BinanceInstrumentBarsNode,
                "get_asset_update_range_map_great_or_equal",
                return_value={},
            ),
            patch(
                "binance_connectors.market_data.binance_bars.fetch_instrument_bars_frame",
                return_value=pd.DataFrame(),
            ) as fetch_bars,
        ):
            result = node.update()

        assert result.empty
        requested_end = fetch_bars.call_args.kwargs["end"]
        assert requested_end.hour == 0
        assert requested_end.minute == 0
        assert requested_end.second == 0
        assert requested_end.microsecond == 0


if __name__ == "__main__":
    unittest.main()
