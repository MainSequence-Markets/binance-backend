"""ADR 0021: the one-off Job moves credentials from per-account Secrets into the encrypted columns."""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from msm.api.accounts import Account
from msm.repositories import crud

from src.account import api_key_fingerprint, services
from src.jobs import migrate_binance_credentials as job

KEY = "AKIAEXAMPLEKEY"
SECRET = "hunter2-secret"
NOW = dt.datetime(2026, 10, 24, 12, 0, tzinfo=dt.timezone.utc)


def account_row(uid: str, *, family: str = "spot", references: dict | None = None) -> dict:
    metadata = {"provider": "binance", "account_family": family}
    if references:
        metadata["credential_references"] = references
    return {
        "uid": uid,
        "unique_identifier": f"{api_key_fingerprint(KEY)}__BINANCE",
        "account_name": uid,
        "metadata_json": metadata,
    }


class CredentialMigrationJobTests(unittest.TestCase):
    def setUp(self) -> None:
        self.accounts: list[dict] = []
        self.details: dict[str, dict | None] = {}
        self.secrets: dict[str, str] = {}
        self.stored: list[dict] = []
        self.metadata_updates: list[dict] = []
        self.loaded: dict[str, services.BinanceCredentials] = {}
        self.account_filters: list[dict] = []

    def run_job(self, *, dry_run: bool = False) -> job.CredentialMigrationReport:
        # The Accounts come from the Markets API (ms-markets ADR 0047): one paged filter call
        # on the Binance identifier suffix, and one update per account whose references go.
        def account_filter(cls, *, limit, offset, order_by=None, **filters):
            self.account_filters.append(filters)
            return [
                SimpleNamespace(model_dump=lambda mode="python", row=row: dict(row))
                for row in self.accounts[offset : offset + limit]
            ]

        def account_update(cls, uid, payload=None, **changes):
            self.metadata_updates.append({"uid": uid, **dict(payload or {}), **changes})
            return None

        def get_model_by_uid(context, *, model, uid):
            detail = self.details.get(uid)
            return {"rows": [detail] if detail else []}

        def store(*, account_uid, account_family, credentials, acting_user_uid, context):
            self.stored.append(
                {"account_uid": account_uid, "family": account_family, "by": acting_user_uid}
            )
            self.loaded[account_uid] = credentials

        def load(*, account_uid, account_family, context):
            return self.loaded[account_uid]

        with (
            patch.object(Account, "filter", classmethod(account_filter)),
            patch.object(Account, "update", classmethod(account_update)),
            patch.object(crud, "get_model_by_uid", get_model_by_uid),
            patch.object(services, "store_account_credentials", store),
            patch.object(services, "load_account_credentials", load),
            self.assertLogs(job.logger, level="INFO") as logs,
        ):
            job.logger.info("start")
            report = job.migrate_account_credentials(
                context="ctx", secret_reader=self.secrets.get, dry_run=dry_run, now=NOW
            )
        self.log_text = "\n".join(logs.output)
        return report

    def test_migrates_each_referenced_account_once_and_forgets_the_names(self) -> None:
        references = {"api_key_secret_name": "K1", "api_secret_secret_name": "S1"}
        self.accounts = [account_row("a1", references=references)]
        self.details["a1"] = {"account_uid": "a1", "api_key_fingerprint": api_key_fingerprint(KEY)}
        self.secrets = {"K1": KEY, "S1": SECRET}

        report = self.run_job()

        self.assertEqual((report.accounts, report.migrated, report.pending), (1, 1, 0))
        self.assertEqual(self.account_filters, [{"unique_identifier_contains": "__BINANCE"}])
        self.assertEqual(self.stored, [{"account_uid": "a1", "family": "spot", "by": None}])
        self.assertEqual(self.loaded["a1"].api_secret, SECRET)
        self.assertEqual(
            self.metadata_updates,
            [
                {
                    "uid": "a1",
                    "metadata_json": {
                        "provider": "binance",
                        "account_family": "spot",
                        "credentials_migrated_at": NOW.isoformat(),
                    },
                }
            ],
        )
        self.assertNotIn(KEY, self.log_text)
        self.assertNotIn(SECRET, self.log_text)

        # Second run: the row holds both envelopes, so nothing is read or written again.
        self.details["a1"].update(api_key="mt1.x.y", api_secret="mt1.x.z")
        self.accounts = [account_row("a1")]
        self.stored.clear()
        self.metadata_updates.clear()
        again = self.run_job()
        self.assertEqual((again.already_migrated, again.migrated), (1, 0))
        self.assertEqual(self.stored, [])
        self.assertEqual(self.metadata_updates, [])

    def test_leftover_references_on_a_migrated_row_are_forgotten(self) -> None:
        references = {"api_key_secret_name": "K1", "api_secret_secret_name": "S1"}
        self.accounts = [account_row("a1", references=references)]
        self.details["a1"] = {"api_key_fingerprint": "fp", "api_key": "mt1.x.y", "api_secret": "mt1.x.z"}

        report = self.run_job()

        self.assertEqual((report.already_migrated, report.references_forgotten), (1, 1))
        self.assertEqual(self.stored, [])
        self.assertNotIn("credential_references", self.metadata_updates[0]["metadata_json"])

    def test_a_fingerprint_mismatch_or_missing_secret_is_counted_and_left_pending(self) -> None:
        self.accounts = [
            account_row("mismatch", references={"api_key_secret_name": "K1", "api_secret_secret_name": "S1"}),
            account_row("missing", references={"api_key_secret_name": "K2", "api_secret_secret_name": "S2"}),
            account_row("unreferenced"),
            account_row("no-detail", references={"api_key_secret_name": "K1", "api_secret_secret_name": "S1"}),
        ]
        self.details["mismatch"] = {"api_key_fingerprint": "someone-else"}
        self.details["missing"] = {"api_key_fingerprint": api_key_fingerprint(KEY)}
        self.details["unreferenced"] = {"api_key_fingerprint": api_key_fingerprint(KEY)}
        self.secrets = {"K1": KEY, "S1": SECRET}

        report = self.run_job()

        self.assertEqual(report.fingerprint_mismatch, 1)
        self.assertEqual(report.secret_missing, 1)
        self.assertEqual(report.without_references, 1)
        self.assertEqual(report.without_detail_row, 1)
        self.assertEqual(report.pending, 2)
        self.assertEqual(self.stored, [])
        self.assertEqual(self.metadata_updates, [])
        self.assertIn("someone-else", self.log_text)
        self.assertNotIn(KEY, self.log_text)
        self.assertNotIn(SECRET, self.log_text)

    def test_dry_run_verifies_but_changes_nothing(self) -> None:
        references = {"api_key_secret_name": "K1", "api_secret_secret_name": "S1"}
        self.accounts = [account_row("a1", references=references)]
        self.details["a1"] = {"api_key_fingerprint": api_key_fingerprint(KEY)}
        self.secrets = {"K1": KEY, "S1": SECRET}

        report = self.run_job(dry_run=True)

        self.assertEqual((report.migrated, report.dry_run), (1, True))
        self.assertEqual(self.stored, [])
        self.assertEqual(self.metadata_updates, [])

    def test_main_prints_counts_only_and_fails_while_accounts_are_pending(self) -> None:
        reports = iter(
            [
                job.CredentialMigrationReport(accounts=2, migrated=1, secret_missing=1),
                job.CredentialMigrationReport(accounts=2, already_migrated=2),
            ]
        )
        output = io.StringIO()
        with (
            patch("src.assets.msm_runtime.create_api_markets_runtime", return_value=type("R", (), {"context": "ctx"})()),
            patch.object(job, "migrate_account_credentials", side_effect=lambda **_: next(reports)),
            redirect_stdout(output),
        ):
            first = job.main(["--dry-run"])
            second = job.main([])
        lines = [json.loads(line) for line in output.getvalue().splitlines()]

        self.assertEqual((first, second), (1, 0))
        self.assertEqual(lines[0]["pending"], 1)
        self.assertEqual(lines[1]["pending"], 0)
        self.assertEqual(set(lines[0]), set(job.CredentialMigrationReport().as_dict()))

    def test_job_reads_secrets_without_a_cache_and_logs_no_values(self) -> None:
        import inspect

        source = inspect.getsource(job)
        self.assertNotIn("lru_cache", source)
        self.assertNotIn("print(credentials", source)
        self.assertIn("Secret.get_or_none", source)


class RevisionTests(unittest.TestCase):
    def test_revision_0018_adds_the_credential_columns_to_both_detail_tables(self) -> None:
        import importlib

        from src.account.binance_account_details import (
            BinanceFuturesAccountDetail,
            BinanceSpotAccountDetails,
        )

        revision = importlib.import_module(
            "src.migrations.versions.binance_connectors."
            "0018_adr_0021_encrypted_account_credentials"
        )
        self.assertEqual((revision.revision, revision.down_revision), ("0018", "0017"))
        self.assertEqual(
            revision.ACCOUNT_DETAIL_TABLES,
            (BinanceSpotAccountDetails.__table__.name, BinanceFuturesAccountDetail.__table__.name),
        )
        import inspect

        source = inspect.getsource(revision.upgrade)
        for column in ("api_key", "api_secret", "credentials_updated_at", "credentials_updated_by_user_uid"):
            self.assertIn(f'"{column}"', source)
        self.assertIn("sa.Text()", source)
        # Autogenerate renders sa.Text(); the revision never imports the type or the Secret.
        self.assertNotIn("metatables", inspect.getsource(revision))

    def test_revision_0018_has_one_successor(self) -> None:
        import importlib
        import pkgutil

        import src.migrations.versions.binance_connectors as package

        down_revisions = []
        for module_info in pkgutil.iter_modules(package.__path__):
            module = importlib.import_module(f"{package.__name__}.{module_info.name}")
            down_revisions.append(getattr(module, "down_revision", None))
        self.assertEqual(down_revisions.count("0017"), 1)
        # 0019 (ms-markets ADR 0047 series instances) follows it; the history stays linear.
        self.assertEqual(down_revisions.count("0018"), 1)


if __name__ == "__main__":
    unittest.main()
