from __future__ import annotations

import sys
import types
import unittest

from src.account import (
    BINANCE_ACCOUNT_FAMILIES,
    BINANCE_SPOT_ACCOUNT_FAMILY,
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY,
    account_family_venue,
    api_key_fingerprint,
    build_account_unique_identifier,
    normalize_account_family,
)
from src.settings import (
    BINANCE_FUTURES_UID_SUFFIX,
    BINANCE_FUTURES_VENUE,
    BINANCE_UID_SUFFIX,
    BINANCE_VENUE,
)

_API_KEY = "EXAMPLEbinanceAPIkey0123456789"


class AccountFamilyTests(unittest.TestCase):
    def test_supported_families(self) -> None:
        self.assertEqual(
            BINANCE_ACCOUNT_FAMILIES,
            (BINANCE_SPOT_ACCOUNT_FAMILY, BINANCE_USDM_FUTURES_ACCOUNT_FAMILY),
        )

    def test_normalize_accepts_aliases_and_rejects_unknown(self) -> None:
        self.assertEqual(normalize_account_family(" SPOT "), "spot")
        self.assertEqual(normalize_account_family("usdm_futures"), "usdm_futures")
        with self.assertRaises(ValueError):
            normalize_account_family("options")

    def test_family_venue(self) -> None:
        self.assertEqual(account_family_venue("spot"), BINANCE_VENUE)
        self.assertEqual(account_family_venue("usdm_futures"), BINANCE_FUTURES_VENUE)


class ApiKeyFingerprintTests(unittest.TestCase):
    def test_fingerprint_is_stable_16_char_hex(self) -> None:
        fp = api_key_fingerprint(_API_KEY)
        self.assertEqual(len(fp), 16)
        self.assertTrue(all(c in "0123456789abcdef" for c in fp))
        self.assertEqual(fp, api_key_fingerprint(_API_KEY))

    def test_fingerprint_normalizes_whitespace(self) -> None:
        self.assertEqual(api_key_fingerprint(_API_KEY), api_key_fingerprint(f"  {_API_KEY}  "))

    def test_fingerprint_does_not_contain_the_key(self) -> None:
        # The identity must not leak the API key.
        self.assertNotIn(_API_KEY, api_key_fingerprint(_API_KEY))

    def test_empty_key_rejected(self) -> None:
        with self.assertRaises(ValueError):
            api_key_fingerprint("   ")


class AccountUniqueIdentifierTests(unittest.TestCase):
    def test_uses_project_venue_suffix_per_family(self) -> None:
        spot = build_account_unique_identifier(account_family="spot", api_key=_API_KEY)
        fut = build_account_unique_identifier(account_family="usdm_futures", api_key=_API_KEY)
        self.assertTrue(spot.endswith(BINANCE_UID_SUFFIX))
        self.assertTrue(fut.endswith(BINANCE_FUTURES_UID_SUFFIX))

    def test_stable_per_key_and_family(self) -> None:
        first = build_account_unique_identifier(account_family="spot", api_key=_API_KEY)
        again = build_account_unique_identifier(account_family="SPOT", api_key=f" {_API_KEY} ")
        self.assertEqual(first, again)

    def test_distinct_per_family_and_per_key(self) -> None:
        spot = build_account_unique_identifier(account_family="spot", api_key=_API_KEY)
        fut = build_account_unique_identifier(account_family="usdm_futures", api_key=_API_KEY)
        other_key = build_account_unique_identifier(account_family="spot", api_key="anotherKey999")
        self.assertNotEqual(spot, fut)
        self.assertNotEqual(spot, other_key)

    def test_identifier_does_not_leak_the_key(self) -> None:
        uid = build_account_unique_identifier(account_family="spot", api_key=_API_KEY)
        self.assertNotIn(_API_KEY, uid)


class AccountDetailTableContractTests(unittest.TestCase):
    """ADR 0007 T2: one-to-one AccountTable detail tables (account_uid PK+FK)."""

    def test_detail_tables_have_account_uid_pk_and_fk(self) -> None:
        from src.account.binance_account_details import (
            BinanceFuturesAccountDetail,
            BinanceSpotAccountDetails,
        )

        for table in (BinanceSpotAccountDetails, BinanceFuturesAccountDetail):
            col = table.__table__.c.account_uid
            self.assertTrue(col.primary_key, f"{table.__name__}.account_uid must be PK")
            fks = list(col.foreign_keys)
            self.assertEqual(len(fks), 1, f"{table.__name__}.account_uid must have one FK")
            self.assertTrue(
                fks[0].target_fullname.endswith(".uid"),
                f"{table.__name__} FK should target AccountTable.uid, got {fks[0].target_fullname!r}",
            )

    def test_detail_tables_have_distinct_identifiers_and_tables(self) -> None:
        from src.account.binance_account_details import (
            BinanceFuturesAccountDetail,
            BinanceSpotAccountDetails,
        )

        self.assertEqual(
            BinanceSpotAccountDetails.__markets_base_identifier__,
            "BinanceSpotAccountDetails",
        )
        self.assertTrue(
            BinanceSpotAccountDetails.__metatable_identifier__.endswith(
                ".BinanceSpotAccountDetails"
            )
        )
        self.assertEqual(
            BinanceFuturesAccountDetail.__markets_base_identifier__,
            "BinanceFuturesAccountDetail",
        )
        self.assertTrue(
            BinanceFuturesAccountDetail.__metatable_identifier__.endswith(
                ".BinanceFuturesAccountDetail"
            )
        )
        self.assertNotEqual(
            BinanceSpotAccountDetails.__table__.fullname,
            BinanceFuturesAccountDetail.__table__.fullname,
        )

    def test_spot_and_futures_specific_columns_present(self) -> None:
        from src.account.binance_account_details import (
            BinanceFuturesAccountDetail,
            BinanceSpotAccountDetails,
        )

        spot_cols = {c.name for c in BinanceSpotAccountDetails.__table__.columns}
        fut_cols = {c.name for c in BinanceFuturesAccountDetail.__table__.columns}
        for common in ("account_uid", "account_unique_identifier", "api_key_fingerprint", "raw_account_payload"):
            self.assertIn(common, spot_cols)
            self.assertIn(common, fut_cols)
        self.assertIn("maker_commission", spot_cols)
        self.assertIn("permissions", spot_cols)
        self.assertIn("fee_tier", fut_cols)
        self.assertIn("multi_assets_margin", fut_cols)


class SignedClientAndParsingTests(unittest.TestCase):
    """ADR 0007 T4: signing determinism, balance parsing, secret handling (no network)."""

    def test_signature_is_deterministic_hmac_sha256(self) -> None:
        from src.account import services

        s1 = services._sign("timestamp=1&recvWindow=5000", "SECRET")
        s2 = services._sign("timestamp=1&recvWindow=5000", "SECRET")
        self.assertEqual(s1, s2)
        self.assertEqual(len(s1), 64)
        self.assertTrue(all(c in "0123456789abcdef" for c in s1))

    def test_spot_balances_drop_zero_and_sum_free_locked(self) -> None:
        from src.account import services

        balances = services._spot_balances(
            {"balances": [{"asset": "BTC", "free": "1.5", "locked": "0.5"}, {"asset": "ETH", "free": "0", "locked": "0"}]}
        )
        self.assertEqual(balances, [{"asset": "BTC", "quantity": 2.0}])

    def test_futures_balances_use_wallet_balance(self) -> None:
        from src.account import services

        balances = services._futures_balances(
            {"assets": [{"asset": "USDT", "walletBalance": "100.0"}, {"asset": "BNB", "walletBalance": "0"}]}
        )
        self.assertEqual(balances, [{"asset": "USDT", "quantity": 100.0}])

    def test_strip_balances_removes_arrays_keeps_metadata(self) -> None:
        from src.account import services

        stripped = services._strip_balances(
            {"canTrade": True, "balances": [1], "assets": [2], "positions": [3]}
        )
        self.assertEqual(stripped, {"canTrade": True})

    def test_read_account_signs_with_the_supplied_credentials(self) -> None:
        from unittest.mock import patch

        from src.account import api_key_fingerprint, services

        calls: dict[str, object] = {}

        def _signed_get(**kwargs):
            calls.update(kwargs)
            return {
                "canTrade": True,
                "balances": [{"asset": "USDT", "free": "1.0", "locked": "2.0"}],
            }

        credentials = services.BinanceCredentials(api_key="KEY123", api_secret="SECRET123")
        with patch.object(services, "_signed_get", side_effect=_signed_get):
            snapshot = services.read_binance_account(
                account_family="spot", credentials=credentials, now_ms=123
            )

        self.assertEqual(calls["api_key"], "KEY123")
        self.assertEqual(calls["api_secret"], "SECRET123")
        self.assertEqual(snapshot.api_key_fingerprint, api_key_fingerprint("KEY123"))
        self.assertEqual(snapshot.balances, [{"asset": "USDT", "quantity": 3.0}])
        self.assertNotIn("SECRET123", repr(snapshot))

    def test_services_never_read_secrets_or_the_environment_for_credentials(self) -> None:
        # ADR 0021: the only credential sources are the request and the encrypted columns.
        import inspect

        from src.account import services

        source = inspect.getsource(services)
        for forbidden in ("Secret.get", "os.environ", "getenv", "BINANCE_API_KEY", "lru_cache"):
            self.assertNotIn(forbidden, source, forbidden)


class BinanceCredentialsTests(unittest.TestCase):
    """ADR 0021: credentials travel together and are redacted everywhere they could be shown."""

    def test_values_are_stripped_and_required(self) -> None:
        from src.account.services import BinanceCredentials

        credentials = BinanceCredentials(api_key="  KEY  ", api_secret=" SECRET ")
        self.assertEqual((credentials.api_key, credentials.api_secret), ("KEY", "SECRET"))
        with self.assertRaises(ValueError):
            BinanceCredentials(api_key="   ", api_secret="SECRET")
        with self.assertRaises(ValueError):
            BinanceCredentials(api_key="KEY", api_secret="")

    def test_repr_and_str_show_only_the_fingerprint(self) -> None:
        from src.account import api_key_fingerprint
        from src.account.services import BinanceCredentials

        credentials = BinanceCredentials(api_key=_API_KEY, api_secret="the-secret-value")
        for text in (repr(credentials), str(credentials), f"{credentials}"):
            self.assertIn(api_key_fingerprint(_API_KEY), text)
            self.assertNotIn(_API_KEY, text)
            self.assertNotIn("the-secret-value", text)
        self.assertEqual(credentials.fingerprint, api_key_fingerprint(_API_KEY))


class _KeyringTestCase(unittest.TestCase):
    """Injects a keyring for ``BINANCE_CONNECTORS_DATA_KEY`` without the platform (ADR 0025)."""

    SECRET = "BINANCE_CONNECTORS_DATA_KEY"

    def setUp(self) -> None:
        from metatables.encryption import Keyring, set_keyring_source

        self.keyring = Keyring.new("2026-10")
        self.available = True

        def source(name: str) -> str:
            from metatables.encryption import EncryptionError

            if name != self.SECRET or not self.available:
                raise EncryptionError(
                    f"The Secret {name} cannot be read by this identity: Forbidden.",
                    code="secret_unavailable",
                    secret=name,
                )
            return self.keyring.render()

        set_keyring_source(source)
        self.addCleanup(set_keyring_source, None)

    def envelope(self, plaintext: str, *, table: str, column: str) -> str:
        from metatables.encryption import column_context, encrypt_value

        return encrypt_value(plaintext, keyring=self.keyring, context=column_context(table, column))


class EncryptedCredentialColumnTests(_KeyringTestCase):
    """ADR 0021 write path: the model's EncryptedString columns seal values before they leave."""

    def test_detail_tables_declare_encrypted_credential_columns_bound_to_their_own_table(
        self,
    ) -> None:
        from metatables import EncryptedString
        from src.account.binance_account_details import (
            CREDENTIAL_COLUMNS,
            BinanceFuturesAccountDetail,
            BinanceSpotAccountDetails,
        )

        self.assertEqual(CREDENTIAL_COLUMNS, ("api_key", "api_secret"))
        for model in (BinanceSpotAccountDetails, BinanceFuturesAccountDetail):
            table = model.__table__
            for name in CREDENTIAL_COLUMNS:
                column = table.c[name]
                self.assertIsInstance(column.type, EncryptedString, f"{table.name}.{name}")
                self.assertEqual(column.type.secret, self.SECRET)
                self.assertEqual(column.type.context, f"{table.name}.{name}")
                self.assertTrue(column.nullable)
                self.assertFalse(column.index or column.unique or column.primary_key)
            self.assertIn("credentials_updated_at", table.c)
            self.assertIn("credentials_updated_by_user_uid", table.c)
            self.assertIn("api_key_fingerprint", table.c)

    def test_compiled_writes_carry_envelopes_and_no_plaintext(self) -> None:
        import re

        from sqlalchemy import update
        from sqlalchemy.dialects.postgresql import insert as postgresql_insert

        from metatables.compiled_sql.v1 import compile_sqlalchemy_statement
        from metatables.encryption import is_envelope
        from src.account.binance_account_details import BinanceSpotAccountDetails as Model
        from src.account.services import BinanceCredentials, credential_column_values

        credentials = BinanceCredentials(api_key="AKIAEXAMPLEKEY", api_secret="hunter2-secret")
        values = credential_column_values(credentials, acting_user_uid="user-1")
        statements = {
            "update": update(Model).where(Model.account_uid == "u").values(**values),
            "insert": postgresql_insert(Model).values(account_uid="u", **values),
        }
        for label, statement in statements.items():
            operation = compile_sqlalchemy_statement(
                statement, operation=label, data_source_uid="ds", dialect="postgresql"
            )
            serialized = operation.model_dump_json()
            sealed = [v for v in re.findall(r"mt1\.[^\"]+", serialized) if is_envelope(v)]
            self.assertEqual(len(sealed), 2, label)
            self.assertTrue(all(v.startswith("mt1.2026-10.") for v in sealed), label)
            self.assertNotIn("AKIAEXAMPLEKEY", serialized, label)
            self.assertNotIn("hunter2-secret", serialized, label)
            self.assertIn(credentials.fingerprint, serialized, label)

    def test_a_write_fails_closed_when_the_keyring_secret_is_unavailable(self) -> None:
        from sqlalchemy import update

        from metatables import EncryptionError
        from metatables.compiled_sql.v1 import compile_sqlalchemy_statement
        from metatables.encryption import forget_keyrings
        from src.account.binance_account_details import BinanceSpotAccountDetails as Model

        self.available = False
        forget_keyrings()
        with self.assertRaises(EncryptionError) as refused:
            compile_sqlalchemy_statement(
                update(Model).where(Model.account_uid == "u").values(api_key="AKIAEXAMPLEKEY"),
                operation="update",
                data_source_uid="ds",
                dialect="postgresql",
            )
        self.assertEqual(refused.exception.code, "secret_unavailable")
        self.assertIn(self.SECRET, str(refused.exception))
        self.assertNotIn("AKIAEXAMPLEKEY", str(refused.exception))


class CredentialReadPathTests(_KeyringTestCase):
    """ADR 0021 read path: decrypt through the client, refuse plaintext, fail closed."""

    def setUp(self) -> None:
        super().setUp()
        from src.account.binance_account_details import BinanceSpotAccountDetails

        self.model = BinanceSpotAccountDetails
        self.table = BinanceSpotAccountDetails.__table__.name

    def row(self, api_key: str = "AKIAEXAMPLEKEY", api_secret: str = "hunter2-secret") -> dict:
        return {
            "account_uid": "account-uid",
            "api_key_fingerprint": "fp",
            "api_key": self.envelope(api_key, table=self.table, column="api_key"),
            "api_secret": self.envelope(api_secret, table=self.table, column="api_secret"),
        }

    def test_envelopes_decrypt_into_credentials(self) -> None:
        from src.account.services import credentials_from_detail_row, detail_row_has_credentials

        row = self.row()
        self.assertTrue(detail_row_has_credentials(row))
        credentials = credentials_from_detail_row(
            row, detail_model=self.model, account_uid="account-uid"
        )
        self.assertEqual((credentials.api_key, credentials.api_secret), ("AKIAEXAMPLEKEY", "hunter2-secret"))

    def test_a_row_without_credentials_is_reported_not_guessed(self) -> None:
        from src.account.services import (
            CredentialsUnavailableError,
            credentials_from_detail_row,
            detail_row_has_credentials,
        )

        for row in (None, {}, {"api_key": self.row()["api_key"], "api_secret": None}):
            self.assertFalse(detail_row_has_credentials(row))
            with self.assertRaises(CredentialsUnavailableError) as refused:
                credentials_from_detail_row(row, detail_model=self.model, account_uid="account-uid")
            self.assertIn("no stored credentials", str(refused.exception))
            self.assertIn("account-uid", str(refused.exception))

    def test_plaintext_in_the_column_is_refused_never_used(self) -> None:
        from src.account.services import CredentialsUnavailableError, credentials_from_detail_row

        row = self.row()
        row["api_secret"] = "hunter2-secret"
        with self.assertRaises(CredentialsUnavailableError) as refused:
            credentials_from_detail_row(row, detail_model=self.model, account_uid="account-uid")
        self.assertIn("api_secret", str(refused.exception))
        self.assertNotIn("hunter2-secret", str(refused.exception))

    def test_an_envelope_from_another_column_or_table_does_not_open(self) -> None:
        from src.account.binance_account_details import BinanceFuturesAccountDetail
        from src.account.services import CredentialsUnavailableError, credentials_from_detail_row

        row = self.row()
        row["api_key"] = self.envelope(
            "AKIAEXAMPLEKEY", table=BinanceFuturesAccountDetail.__table__.name, column="api_key"
        )
        with self.assertRaises(CredentialsUnavailableError) as refused:
            credentials_from_detail_row(row, detail_model=self.model, account_uid="account-uid")
        self.assertIn("invalid_envelope", str(refused.exception))

    def test_without_the_secret_the_read_fails_and_names_it(self) -> None:
        from metatables.encryption import forget_keyrings
        from src.account.services import CredentialsUnavailableError, credentials_from_detail_row

        row = self.row()
        self.available = False
        forget_keyrings()
        with self.assertRaises(CredentialsUnavailableError) as refused:
            credentials_from_detail_row(row, detail_model=self.model, account_uid="account-uid")
        message = str(refused.exception)
        self.assertIn(self.SECRET, message)
        self.assertIn("secret_unavailable", message)
        self.assertNotIn("AKIAEXAMPLEKEY", message)
        self.assertNotIn("BINANCE_API_KEY", message.replace(self.SECRET, ""))

    def test_load_reads_the_detail_row_by_account_uid(self) -> None:
        from unittest.mock import patch

        from msm.repositories import crud

        from src.account import services

        captured: dict[str, object] = {}

        def fake_get_model_by_uid(context, *, model, uid):
            captured.update(context=context, model=model, uid=uid)
            return {"rows": [self.row()]}

        context = object()
        with patch.object(crud, "get_model_by_uid", fake_get_model_by_uid):
            credentials = services.load_account_credentials(
                account_uid="account-uid", account_family="spot", context=context
            )

        self.assertEqual(captured, {"context": context, "model": self.model, "uid": "account-uid"})
        self.assertEqual(credentials.api_key, "AKIAEXAMPLEKEY")

    def test_store_updates_only_the_credential_columns_through_the_model(self) -> None:
        from unittest.mock import patch

        from msm.repositories import crud

        from src.account import services

        captured: dict[str, object] = {}

        def fake_update_model(context, *, model, uid, values, returning):
            captured.update(context=context, model=model, uid=uid, values=values, returning=returning)
            return {"rows": []}

        credentials = services.BinanceCredentials(api_key="AKIAEXAMPLEKEY", api_secret="s")
        with patch.object(crud, "update_model", fake_update_model):
            services.store_account_credentials(
                account_uid="account-uid",
                account_family="usdm_futures",
                credentials=credentials,
                acting_user_uid="person-1",
                context="ctx",
            )

        from src.account.binance_account_details import BinanceFuturesAccountDetail

        self.assertEqual(captured["model"], BinanceFuturesAccountDetail)
        self.assertEqual((captured["uid"], captured["returning"], captured["context"]), ("account-uid", False, "ctx"))
        values = captured["values"]
        self.assertEqual(
            set(values),
            {"api_key", "api_secret", "api_key_fingerprint", "credentials_updated_at", "credentials_updated_by_user_uid"},
        )
        self.assertEqual(values["credentials_updated_by_user_uid"], "person-1")
        self.assertEqual(values["api_key_fingerprint"], credentials.fingerprint)

    def test_refresh_uses_the_stored_credentials_and_keeps_them(self) -> None:
        from unittest.mock import patch

        from src.account import services

        credentials = services.BinanceCredentials(api_key="AKIAEXAMPLEKEY", api_secret="s")
        captured: dict[str, object] = {}

        def fake_register(**kwargs):
            captured.update(kwargs)
            return "result"

        with (
            patch.object(services, "load_account_credentials", return_value=credentials) as load,
            patch.object(services, "register_binance_account", side_effect=fake_register),
        ):
            result = services.refresh_binance_account(
                account_uid="account-uid", account_family="spot", account_name="n", context="ctx"
            )

        self.assertEqual(result, "result")
        load.assert_called_once_with(account_uid="account-uid", account_family="spot", context="ctx")
        self.assertIs(captured["credentials"], credentials)
        self.assertFalse(captured["store_credentials"])


class AccountRegistrationServiceTests(unittest.TestCase):
    def test_detail_upsert_uses_runtime_repository_context(self) -> None:
        from unittest.mock import Mock, patch

        from src.account import services

        calls: dict[str, object] = {}
        runtime_context = object()
        runtime = types.SimpleNamespace(context=runtime_context)

        msm_module = types.ModuleType("msm")
        msm_module.__path__ = []
        msm_api_module = types.ModuleType("msm.api")
        msm_api_module.__path__ = []
        msm_accounts_module = types.ModuleType("msm.api.accounts")

        class FakeAccount:
            @staticmethod
            def upsert(**kwargs):
                calls["account_upsert"] = kwargs
                return types.SimpleNamespace(uid="account-uid")

        class FakeAccountHoldingsSet:
            @staticmethod
            def upsert(**kwargs):
                calls["holdings_set_upsert"] = kwargs
                return types.SimpleNamespace(uid="holdings-set-uid")

        msm_accounts_module.Account = FakeAccount
        msm_accounts_module.AccountHoldingsSet = FakeAccountHoldingsSet

        msm_api_base_module = types.ModuleType("msm.api.base")
        msm_api_base_module.operation_result_rows = lambda result: result.get("rows", [])

        msm_data_nodes_module = types.ModuleType("msm.data_nodes")
        msm_data_nodes_module.__path__ = []
        msm_data_nodes_accounts_module = types.ModuleType("msm.data_nodes.accounts")

        class FakeAccountHoldings:
            @staticmethod
            def default_config():
                return {}

        msm_data_nodes_accounts_module.AccountHoldings = FakeAccountHoldings

        msm_repositories_module = types.ModuleType("msm.repositories")
        msm_repositories_module.__path__ = []
        msm_repositories_crud_module = types.ModuleType("msm.repositories.crud")

        def fake_upsert_model(context, *, model, values, conflict_columns):
            calls["upsert_context"] = context
            calls["upsert_model"] = model
            calls["upsert_values"] = values
            calls["upsert_conflict_columns"] = conflict_columns
            return {"rows": []}

        msm_repositories_crud_module.upsert_model = fake_upsert_model

        msm_services_module = types.ModuleType("msm.services")
        msm_services_module.build_account_holdings_frame = lambda **kwargs: kwargs

        src_assets_module = types.ModuleType("src.assets")
        src_assets_module.__path__ = []
        src_assets_runtime_module = types.ModuleType("src.assets.msm_runtime")

        def fake_create_spot_markets_runtime(**kwargs):
            calls["spot_runtime_kwargs"] = kwargs
            return runtime

        def fake_create_futures_markets_runtime(**kwargs):
            calls["futures_runtime_kwargs"] = kwargs
            return runtime

        src_assets_runtime_module.create_spot_markets_runtime = fake_create_spot_markets_runtime
        src_assets_runtime_module.create_futures_markets_runtime = fake_create_futures_markets_runtime

        fake_modules = {
            "msm": msm_module,
            "msm.api": msm_api_module,
            "msm.api.accounts": msm_accounts_module,
            "msm.api.base": msm_api_base_module,
            "msm.data_nodes": msm_data_nodes_module,
            "msm.data_nodes.accounts": msm_data_nodes_accounts_module,
            "msm.repositories": msm_repositories_module,
            "msm.repositories.crud": msm_repositories_crud_module,
            "msm.services": msm_services_module,
            "src.assets": src_assets_module,
            "src.assets.msm_runtime": src_assets_runtime_module,
        }
        credentials = services.BinanceCredentials(api_key="KEY123", api_secret="SECRET123")
        snapshot = services.BinanceAccountSnapshot(
            account_family="spot",
            api_key_fingerprint="fingerprint",
            balances=[],
            raw_payload={"canTrade": True},
        )

        class FakeDetailModel:
            __metatable_identifier__ = "FakeDetailModel"

        fake_detail_model = FakeDetailModel

        with (
            patch.dict(sys.modules, fake_modules),
            patch.object(services, "read_binance_account", return_value=snapshot),
            patch.object(
                services,
                "_detail_table_and_values",
                return_value=(fake_detail_model, {"account_unique_identifier": "uid"}),
            ),
            patch.object(services, "_ensure_currency_assets_registered", return_value=set()),
            patch.object(services, "_holdings_positions", return_value=[]),
        ):
            result = services.register_binance_account(
                account_family="spot",
                credentials=credentials,
                acting_user_uid="person-1",
                now_ms=123,
            )

        self.assertIs(calls["upsert_context"], runtime_context)
        self.assertIs(calls["upsert_model"], fake_detail_model)
        self.assertEqual(
            calls["spot_runtime_kwargs"]["models"],
            [fake_detail_model, "AssetSnapshotsStorage", "AccountHoldingsStorage"],
        )
        self.assertNotIn("futures_runtime_kwargs", calls)
        self.assertEqual(calls["upsert_values"]["account_uid"], "account-uid")
        self.assertEqual(calls["upsert_conflict_columns"], ("account_uid",))
        self.assertEqual(result.account_uid, "account-uid")
        # ADR 0021: the credentials go to the detail row through the model, with who stored them;
        # the Account's metadata carries no Secret names.
        values = calls["upsert_values"]
        self.assertEqual((values["api_key"], values["api_secret"]), ("KEY123", "SECRET123"))
        self.assertEqual(values["api_key_fingerprint"], credentials.fingerprint)
        self.assertEqual(values["credentials_updated_by_user_uid"], "person-1")
        self.assertIsNotNone(values["credentials_updated_at"])
        self.assertEqual(
            calls["account_upsert"]["metadata_json"],
            {"provider": "binance", "account_family": "spot"},
        )
        self.assertNotIn("credential_references", str(calls["account_upsert"]))

        # A refresh re-reads with the stored credentials and leaves the columns alone.
        calls.clear()
        with (
            patch.dict(sys.modules, fake_modules),
            patch.object(services, "read_binance_account", return_value=snapshot),
            patch.object(
                services,
                "_detail_table_and_values",
                return_value=(fake_detail_model, {"account_unique_identifier": "uid"}),
            ),
            patch.object(services, "_ensure_currency_assets_registered", return_value=set()),
            patch.object(services, "_holdings_positions", return_value=[]),
        ):
            services.register_binance_account(
                account_family="spot", credentials=credentials, store_credentials=False
            )
        for column in ("api_key", "api_secret", "credentials_updated_at", "credentials_updated_by_user_uid"):
            self.assertNotIn(column, calls["upsert_values"], column)

    def test_operation_context_accepts_a_repository_context_directly(self) -> None:
        from msm.repositories.base import MarketsRepositoryContext

        from src.account import services

        # As built by msm.start_engine: no explicit DataSource; the MetaTables runtime supplies it.
        context = MarketsRepositoryContext()

        self.assertIs(services._markets_operation_context(context), context)
        with self.assertRaises(TypeError):
            services._markets_operation_context(object())


class HoldingsAssetMappingTests(unittest.TestCase):
    """ADR 0007 T5 follow-up: Binance balance -> registered Asset.unique_identifier mapping."""

    def test_currency_identifier_uses_project_builders_per_family(self) -> None:
        from src.account.services import binance_asset_to_currency_identifier

        self.assertEqual(binance_asset_to_currency_identifier("BTC", "spot"), "BTC__BINANCE")
        # symbol is upper-cased and family is normalized
        self.assertEqual(binance_asset_to_currency_identifier("usdt", " SPOT "), "USDT__BINANCE")
        self.assertEqual(
            binance_asset_to_currency_identifier("USDT", "usdm_futures"), "USDT__BINANCE_FUTURES"
        )

    def test_currency_identifier_rejects_empty_symbol(self) -> None:
        from src.account.services import binance_asset_to_currency_identifier

        with self.assertRaises(ValueError):
            binance_asset_to_currency_identifier("  ", "spot")

    def test_positions_emitted_only_for_registered_assets(self) -> None:
        from src.account.services import _holdings_positions

        balances = [
            {"asset": "BTC", "quantity": 2.0},
            {"asset": "DOGE", "quantity": 5.0},  # not registered -> skipped
        ]
        positions = _holdings_positions(
            balances, "spot", registered_identifiers={"BTC__BINANCE"}
        )
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0]["asset_identifier"], "BTC__BINANCE")
        self.assertEqual(positions[0]["quantity"], 2.0)
        self.assertEqual(positions[0]["direction"], 1)
        self.assertEqual(positions[0]["extra_details"], {"binance_asset": "BTC"})

    def test_positions_carry_sign_in_direction_and_positive_quantity(self) -> None:
        from src.account.services import _holdings_positions

        positions = _holdings_positions(
            [{"asset": "USDT", "quantity": -3.0}],
            "usdm_futures",
            registered_identifiers={"USDT__BINANCE_FUTURES"},
        )
        self.assertEqual(len(positions), 1)
        self.assertEqual(positions[0]["asset_identifier"], "USDT__BINANCE_FUTURES")
        self.assertEqual(positions[0]["quantity"], 3.0)
        self.assertEqual(positions[0]["direction"], -1)

    def test_no_registered_assets_yields_no_positions(self) -> None:
        from src.account.services import _holdings_positions

        positions = _holdings_positions(
            [{"asset": "BTC", "quantity": 2.0}], "spot", registered_identifiers=set()
        )
        self.assertEqual(positions, [])

    def test_account_currency_registration_publishes_asset_snapshots(self) -> None:
        from unittest.mock import Mock, patch

        from src.account import services

        created: list[str] = []

        def fake_asset_upsert(*, unique_identifier: str, asset_type: str):
            created.append(unique_identifier)
            return types.SimpleNamespace(
                unique_identifier=unique_identifier,
                asset_type=asset_type,
            )

        with (
            patch(
                "src.assets.msm_asset_registry.query_msm_assets_by_unique_identifier",
                return_value={
                    "BTC__BINANCE": types.SimpleNamespace(
                        unique_identifier="BTC__BINANCE",
                        asset_type="currency",
                    )
                },
            ),
            patch(
                "src.assets.msm_asset_registry._load_msm_assets_api",
                return_value=(
                    types.SimpleNamespace(upsert=fake_asset_upsert),
                    types.SimpleNamespace(upsert=Mock()),
                ),
            ) as api_loader_mock,
            patch(
                "src.assets.msm_asset_registry.publish_msm_asset_registration_snapshots"
            ) as snapshots_mock,
        ):
            registered = services._ensure_currency_assets_registered(
                {"BTC__BINANCE", "DOGE__BINANCE"}
            )

        self.assertEqual(registered, {"BTC__BINANCE", "DOGE__BINANCE"})
        self.assertEqual(created, ["DOGE__BINANCE"])
        _, asset_type_api = api_loader_mock.return_value
        asset_type_api.upsert.assert_called_once_with(
            asset_type="currency",
            display_name="Currency",
            description="Currency asset.",
        )
        snapshots_mock.assert_called_once()
        self.assertEqual(snapshots_mock.call_args.kwargs["time_index"], None)
        self.assertEqual(
            [
                {
                    "asset_identifier": definition.unique_identifier,
                    **definition.snapshot,
                }
                for definition in snapshots_mock.call_args.args[0]
            ],
            [
                {"asset_identifier": "BTC__BINANCE"},
                {"asset_identifier": "DOGE__BINANCE"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
