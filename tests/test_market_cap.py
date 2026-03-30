from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.extractors.market_cap import (
    _coerce_artifact_content_to_text,
    _looks_like_http_url,
    load_market_cap_state_artifact,
)


class MarketCapArtifactContentTests(unittest.TestCase):
    def test_looks_like_http_url(self) -> None:
        self.assertTrue(_looks_like_http_url("https://example.com/data.csv?sig=abc"))
        self.assertFalse(_looks_like_http_url("market_cap_top_100.csv"))

    def test_coerce_artifact_content_reads_existing_path(self) -> None:
        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "market_cap.csv"
            csv_path.write_text("rank,symbol\n1,BTC\n", encoding="utf-8")

            result = _coerce_artifact_content_to_text(str(csv_path))

        self.assertEqual(result, "rank,symbol\n1,BTC\n")

    def test_coerce_artifact_content_downloads_http_url(self) -> None:
        signed_url = "https://storage.googleapis.com/bucket/file.csv?X-Goog-Signature=abc"

        with patch(
            "src.extractors.market_cap.fetch_text",
            return_value="rank,symbol\n1,BTC\n",
        ) as fetch_text_mock:
            result = _coerce_artifact_content_to_text(signed_url)

        self.assertEqual(result, "rank,symbol\n1,BTC\n")
        fetch_text_mock.assert_called_once_with(
            signed_url,
            source_name="Market-cap artifact content",
        )

    def test_load_market_cap_state_artifact_reads_signed_url_content(self) -> None:
        signed_url = "https://storage.googleapis.com/bucket/file.csv?X-Goog-Signature=abc"
        artifact = types.SimpleNamespace(content=signed_url)

        fake_mainsequence = types.ModuleType("mainsequence")
        fake_client = types.ModuleType("mainsequence.client")

        class FakeArtifact:
            @staticmethod
            def get_or_none(**kwargs):  # noqa: ANN003
                del kwargs
                return artifact

        fake_client.Artifact = FakeArtifact
        fake_mainsequence.client = fake_client

        csv_text = (
            "rank,symbol,asset_name,selected_pair,quote_asset,price_usd,"
            "circulating_supply,market_cap_usd\n"
            "1,BTC,Bitcoin,BTCUSDT,USDT,70000,19000000,1330000000000\n"
        )

        with patch.dict(
            sys.modules,
            {
                "mainsequence": fake_mainsequence,
                "mainsequence.client": fake_client,
            },
        ):
            with patch("src.extractors.market_cap.fetch_text", return_value=csv_text):
                entries = load_market_cap_state_artifact()

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].symbol, "BTC")
        self.assertEqual(entries[0].selected_pair, "BTCUSDT")


if __name__ == "__main__":
    unittest.main()
