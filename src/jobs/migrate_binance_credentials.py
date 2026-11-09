"""One-off Main Sequence Job: move Binance account credentials into the encrypted columns (ADR 0021).

Before ADR 0021 a registered account kept only the *names* of two platform Secrets in
``Account.metadata_json.credential_references`` and the API read their values on every refresh.
Now the credentials live in the ``api_key`` and ``api_secret`` ``EncryptedString`` columns of the
account's detail row, sealed under the ``BINANCE_CONNECTORS_DATA_KEY`` Secret. This Job copies each
account's credentials from its referenced Secrets into those columns, exactly once:

1. it lists this project's accounts and reads each detail row;
2. an account whose detail row already holds both envelopes is left alone (idempotent); any
   leftover Secret references on it are forgotten;
3. otherwise it reads the two named Secrets as this Job's workload User, checks that the key's
   fingerprint matches the one recorded at registration, stores both values through the model
   (the compiled statement leaves the process encrypted), reads them back to verify, and removes
   ``credential_references`` from the account's metadata, recording ``credentials_migrated_at``.

It logs counts and account UIDs only, never a credential, a Secret value or an envelope. Its
workload User needs ``value_reader`` on ``BINANCE_CONNECTORS_DATA_KEY`` (declared in the workflow
file) and, by hand, read access to each per-account Secret the accounts still reference. Run it
with ``--dry-run`` first. Once every account reports migrated, this Job and its workflow
declaration are removed together with the per-account Secrets.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import Any

logger = logging.getLogger("binance_connectors.credential_migration")

PAGE_SIZE = 200
REFERENCES_KEY = "credential_references"
MIGRATED_AT_KEY = "credentials_migrated_at"


def read_platform_secret(name: str) -> str | None:
    """Read a named platform Secret as this process's SDK identity; ``None`` when absent or empty.

    No cache: the Job reads each Secret once and keeps nothing after it stores the value.
    """

    from mainsequence.client import Secret

    secret = Secret.get_or_none(name=str(name).strip())
    if secret is None or secret.value is None:
        return None
    value = secret.value
    if hasattr(value, "get_secret_value"):
        value = value.get_secret_value()
    value = str(value).strip()
    return value or None


@dataclass
class CredentialMigrationReport:
    """Counts only; the Job prints this and nothing about any account's credentials."""

    dry_run: bool = False
    accounts: int = 0
    migrated: int = 0
    already_migrated: int = 0
    references_forgotten: int = 0
    without_detail_row: int = 0
    without_references: int = 0
    secret_missing: int = 0
    fingerprint_mismatch: int = 0

    @property
    def pending(self) -> int:
        """Accounts this run could not migrate and that still reference Secrets."""

        return self.secret_missing + self.fingerprint_mismatch

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "pending": self.pending}


def _binance_account_rows(context: Any) -> Iterable[Mapping[str, Any]]:
    """Every Binance ``Account``, paged through the Markets API (ms-markets ADR 0047).

    The connector's account identifiers end in ``__BINANCE`` or ``__BINANCE_FUTURES``.
    """

    from msm.api.accounts import Account

    from src.account.services import is_binance_account_row
    from src.markets_api import filter_rows

    _ = context
    for account in filter_rows(
        Account, page_size=PAGE_SIZE, order_by="uid", unique_identifier_contains="__BINANCE"
    ):
        row = account.model_dump(mode="python")
        if is_binance_account_row(row):
            yield row


def _forget_references(
    context: Any, *, account_uid: str, metadata: Mapping[str, Any], now: dt.datetime
) -> None:
    from msm.api.accounts import Account

    _ = context
    cleaned = {key: value for key, value in metadata.items() if key != REFERENCES_KEY}
    cleaned[MIGRATED_AT_KEY] = now.isoformat()
    Account.update(account_uid, {"metadata_json": cleaned})


def migrate_account_credentials(
    *,
    context: Any,
    secret_reader: Callable[[str], str | None] = read_platform_secret,
    dry_run: bool = False,
    now: dt.datetime | None = None,
) -> CredentialMigrationReport:
    """Copy every account's credentials from its referenced Secrets into its detail row."""

    from msm.api.base import operation_result_rows
    from msm.repositories.crud import get_model_by_uid

    from src.account.services import (
        BinanceCredentials,
        account_family_from_row,
        detail_model_for_family,
        detail_row_has_credentials,
        load_account_credentials,
        store_account_credentials,
    )

    when = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    report = CredentialMigrationReport(dry_run=dry_run)
    for row in _binance_account_rows(context):
        report.accounts += 1
        account_uid = str(row["uid"])
        family = account_family_from_row(row)
        metadata = dict(row.get("metadata_json") or {})
        references = metadata.get(REFERENCES_KEY) or {}
        rows = operation_result_rows(
            get_model_by_uid(context, model=detail_model_for_family(family), uid=account_uid)
        )
        detail = rows[0] if rows else None

        if detail_row_has_credentials(detail):
            report.already_migrated += 1
            if references:
                if not dry_run:
                    _forget_references(context, account_uid=account_uid, metadata=metadata, now=when)
                report.references_forgotten += 1
            continue
        if detail is None:
            logger.warning("Account %s has no detail row; nothing to migrate.", account_uid)
            report.without_detail_row += 1
            continue
        key_name = references.get("api_key_secret_name")
        secret_name = references.get("api_secret_secret_name")
        if not key_name or not secret_name:
            logger.warning(
                "Account %s references no Secrets and holds no credentials; store them through "
                "PATCH /v1/accounts/%s.",
                account_uid,
                account_uid,
            )
            report.without_references += 1
            continue
        api_key = secret_reader(str(key_name))
        api_secret = secret_reader(str(secret_name))
        if not api_key or not api_secret:
            logger.warning(
                "Account %s: Secret %r or %r is missing, empty or not readable by this Job.",
                account_uid,
                key_name,
                secret_name,
            )
            report.secret_missing += 1
            continue
        credentials = BinanceCredentials(api_key=api_key, api_secret=api_secret)
        expected = str(detail.get("api_key_fingerprint") or "")
        if credentials.fingerprint != expected:
            logger.warning(
                "Account %s: Secret %r holds a key with fingerprint %s, but the account was "
                "registered with %s; not migrated.",
                account_uid,
                key_name,
                credentials.fingerprint,
                expected,
            )
            report.fingerprint_mismatch += 1
            continue
        if dry_run:
            report.migrated += 1
            continue
        store_account_credentials(
            account_uid=account_uid,
            account_family=family,
            credentials=credentials,
            acting_user_uid=None,
            context=context,
        )
        stored = load_account_credentials(
            account_uid=account_uid, account_family=family, context=context
        )
        if stored.fingerprint != expected:
            raise RuntimeError(
                f"Account {account_uid}: the stored credentials do not read back with the "
                "expected fingerprint."
            )
        _forget_references(context, account_uid=account_uid, metadata=metadata, now=when)
        report.migrated += 1
        report.references_forgotten += 1
        logger.info("Account %s: credentials migrated into its detail row.", account_uid)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read and verify every account's Secrets; store and change nothing.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    # Revision 0018 must be applied before the credential columns can be written (ADR 0020
    # amendment: the schema gate).
    from src.migrations.schema_gate import skip_if_schema_behind

    if skip_if_schema_behind("Binance credential migration Job"):
        return 0

    from src.assets.msm_runtime import create_api_markets_runtime

    runtime = create_api_markets_runtime()
    report = migrate_account_credentials(context=runtime.context, dry_run=args.dry_run)
    print(json.dumps(report.as_dict(), sort_keys=True), flush=True)
    return 1 if report.pending else 0


if __name__ == "__main__":
    raise SystemExit(main())
