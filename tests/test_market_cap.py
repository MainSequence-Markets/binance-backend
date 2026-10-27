from __future__ import annotations

import sys
import types
import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from mainsequence.client.exceptions import PermissionDeniedError, ServerError
from src.extractors.market_cap import (
    MarketCapArtifactAccessError,
    MarketCapEntry,
    _coerce_artifact_content_to_text,
    _looks_like_http_url,
    get_market_cap_entries,
    load_market_cap_state_artifact,
)

ENTRY = MarketCapEntry(
    rank=1,
    symbol="BTC",
    asset_name="Bitcoin",
    selected_pair="BTCUSDT",
    quote_asset="USDT",
    price_usd=Decimal("70000"),
    circulating_supply=Decimal("19000000"),
    market_cap_usd=Decimal("1330000000000"),
)


def _refusal(action: str, *policies: str) -> PermissionDeniedError:
    """The SDK's typed 403, with the payload the platform's access evaluator sends."""
    return PermissionDeniedError(
        f"This needs the {action} action.",
        payload={
            "detail": f"This needs the {action} action.",
            "code": "missing_action",
            "required_action": action,
            "granting_policies": list(policies),
        },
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


class MarketCapArtifactAccessTests(unittest.TestCase):
    """The CLI-only Artifact path explains the platform's typed refusals."""

    def test_a_refused_read_names_the_missing_policy_and_skips_the_rebuild(self) -> None:
        class RefusedArtifact:
            @staticmethod
            def get_or_none(**kwargs):  # noqa: ANN003
                raise _refusal(
                    "artifacts.read", "artifacts.editor", "artifacts.owner", "artifacts.viewer"
                )

        with (
            patch("mainsequence.client.Artifact", RefusedArtifact),
            patch(
                "src.extractors.market_cap.extract_market_cap_symbols",
                side_effect=AssertionError("a refused read must not rebuild the snapshot"),
            ),
            self.assertRaises(MarketCapArtifactAccessError) as raised,
        ):
            get_market_cap_entries(top_n=10)

        message = str(raised.exception)
        self.assertIn("refused to read the market-cap Artifact 'market_cap_top_10.csv'", message)
        self.assertIn("`artifacts.read`", message)
        self.assertIn("artifacts.viewer", message)
        self.assertIsInstance(raised.exception.__cause__, PermissionDeniedError)

    def test_a_refused_upload_names_the_bucket_policy(self) -> None:
        class Bucket:
            @staticmethod
            def get_or_none(**kwargs):  # noqa: ANN003
                return types.SimpleNamespace(name=kwargs["name"])

        class UploadRefusedArtifact:
            @staticmethod
            def get_or_none(**kwargs):  # noqa: ANN003
                return None

            @staticmethod
            def upload_file(**kwargs):  # noqa: ANN003
                raise _refusal(
                    "buckets.add_artifact", "buckets.contributor", "buckets.editor", "buckets.owner"
                )

        with (
            patch("mainsequence.client.Artifact", UploadRefusedArtifact),
            patch("mainsequence.client.Bucket", Bucket),
            patch("src.extractors.market_cap.extract_market_cap_symbols", return_value=[ENTRY]),
            self.assertRaises(MarketCapArtifactAccessError) as raised,
        ):
            get_market_cap_entries(top_n=10)

        message = str(raised.exception)
        self.assertIn("refused to write the market-cap Artifact", message)
        self.assertIn("`buckets.add_artifact`", message)
        self.assertIn("buckets.contributor", message)
        self.assertIn("`contributor` on the Bucket", message)

    def test_a_missing_snapshot_is_rebuilt_and_uploaded(self) -> None:
        uploads = []

        class Bucket:
            @staticmethod
            def get_or_none(**kwargs):  # noqa: ANN003
                return types.SimpleNamespace(name=kwargs["name"])

        class MissingArtifact:
            @staticmethod
            def get_or_none(**kwargs):  # noqa: ANN003
                return None

            @staticmethod
            def upload_file(**kwargs):  # noqa: ANN003
                uploads.append((kwargs["name"], kwargs["bucket_name"]))
                return types.SimpleNamespace(**kwargs)

        with (
            patch("mainsequence.client.Artifact", MissingArtifact),
            patch("mainsequence.client.Bucket", Bucket),
            patch("src.extractors.market_cap.extract_market_cap_symbols", return_value=[ENTRY]),
        ):
            entries = get_market_cap_entries(top_n=10)

        self.assertEqual(entries, [ENTRY])
        self.assertEqual(uploads, [("market_cap_top_10.csv", "BinanceConnectors")])

    def test_other_platform_errors_propagate_unchanged(self) -> None:
        class FailingArtifact:
            @staticmethod
            def get_or_none(**kwargs):  # noqa: ANN003
                raise ServerError("backend failed")

        with (
            patch("mainsequence.client.Artifact", FailingArtifact),
            self.assertRaises(ServerError),
        ):
            get_market_cap_entries(top_n=10)


if __name__ == "__main__":
    unittest.main()
