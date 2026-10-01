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

    def test_read_account_defaults_key_and_secret_from_platform_secrets(self) -> None:
        from unittest.mock import Mock, patch

        from src.account import api_key_fingerprint, services
        from src.settings import BINANCE_API_KEY_SECRET_NAME, BINANCE_API_SECRET_SECRET_NAME

        calls: dict[str, object] = {}
        store = {
            BINANCE_API_KEY_SECRET_NAME: "KEY123",
            BINANCE_API_SECRET_SECRET_NAME: "SECRET123",
        }

        def _signed_get(**kwargs):
            calls.update(kwargs)
            return {
                "canTrade": True,
                "balances": [{"asset": "USDT", "free": "1.0", "locked": "2.0"}],
            }

        with patch.object(services, "_signed_get", side_effect=_signed_get):
            snapshot = services.read_binance_account(
                account_family="spot",
                secret_lookup=store.get,
                now_ms=123,
            )

        self.assertEqual(calls["api_key"], "KEY123")
        self.assertEqual(calls["api_secret"], "SECRET123")
        self.assertEqual(snapshot.api_key_fingerprint, api_key_fingerprint("KEY123"))
        self.assertEqual(snapshot.balances, [{"asset": "USDT", "quantity": 3.0}])

    def test_secret_resolves_per_fingerprint_then_shared_then_errors(self) -> None:
        from src.account import api_key_fingerprint, services
        from src.settings import BINANCE_API_SECRET_SECRET_NAME

        fp = api_key_fingerprint("KEY123")
        per_key_name = f"{BINANCE_API_SECRET_SECRET_NAME}__{fp}"

        # per-key secret NAME wins over the shared secret name
        store = {per_key_name: "perkey", BINANCE_API_SECRET_SECRET_NAME: "shared"}
        self.assertEqual(services.resolve_api_secret("KEY123", secret_lookup=store.get), "perkey")
        # falls back to the shared secret name when there is no per-key secret
        self.assertEqual(
            services.resolve_api_secret(
                "OTHER", secret_lookup={BINANCE_API_SECRET_SECRET_NAME: "shared"}.get
            ),
            "shared",
        )
        # neither secret present -> error guiding the user to create the MainSequence secret
        with self.assertRaises(RuntimeError):
            services.resolve_api_secret("X", secret_lookup=lambda n: None)

    def test_secret_is_never_read_from_the_environment(self) -> None:
        import os

        from src.account import api_key_fingerprint, services
        from src.settings import BINANCE_API_SECRET_SECRET_NAME

        # Even with env vars set, resolution must ignore them: secret store only.
        fp = api_key_fingerprint("KEY123")
        os.environ[f"{BINANCE_API_SECRET_SECRET_NAME}__{fp}"] = "from-env"
        os.environ[BINANCE_API_SECRET_SECRET_NAME] = "from-env-shared"
        try:
            with self.assertRaises(RuntimeError):
                services.resolve_api_secret("KEY123", secret_lookup=lambda n: None)
        finally:
            os.environ.pop(f"{BINANCE_API_SECRET_SECRET_NAME}__{fp}", None)
            os.environ.pop(BINANCE_API_SECRET_SECRET_NAME, None)


class ApiKeyResolutionTests(unittest.TestCase):
    """`account register` defaults to the BINANCE_API_KEY MainSequence secret when no --api-key."""

    def test_explicit_keys_take_precedence_over_secret(self) -> None:
        from src.account.services import resolve_api_keys

        def _boom(name: str) -> str:  # pragma: no cover - must not be called
            raise AssertionError("secret store must not be queried when --api-key is given")

        self.assertEqual(resolve_api_keys(["A", "B"], secret_lookup=_boom), ["A", "B"])

    def test_falls_back_to_platform_secret_when_no_keys_given(self) -> None:
        from src.account.services import resolve_api_key, resolve_api_keys
        from src.settings import BINANCE_API_KEY_SECRET_NAME

        seen: dict[str, str] = {}

        def _lookup(name: str) -> str:
            seen["name"] = name
            return "SECRETKEY"

        self.assertEqual(resolve_api_keys(None, secret_lookup=_lookup), ["SECRETKEY"])
        self.assertEqual(resolve_api_keys([], secret_lookup=_lookup), ["SECRETKEY"])
        self.assertEqual(resolve_api_key(secret_lookup=_lookup), "SECRETKEY")
        # resolved by the canonical secret name, not an env var
        self.assertEqual(seen["name"], BINANCE_API_KEY_SECRET_NAME)

    def test_whitespace_is_stripped_from_both_sources(self) -> None:
        from src.account.services import resolve_api_keys

        self.assertEqual(resolve_api_keys(["  A  "], secret_lookup=lambda n: None), ["A"])
        self.assertEqual(
            resolve_api_keys(None, secret_lookup=lambda n: "  SECRETKEY  "), ["SECRETKEY"]
        )

    def test_errors_when_no_key_anywhere(self) -> None:
        from src.account.services import resolve_api_keys

        with self.assertRaises(ValueError):
            resolve_api_keys(None, secret_lookup=lambda n: None)
        # whitespace-only flag is dropped, then the secret store is empty -> error
        with self.assertRaises(ValueError):
            resolve_api_keys(["   "], secret_lookup=lambda n: None)


class AccountRegistrationServiceTests(unittest.TestCase):
    def test_detail_upsert_uses_runtime_repository_context(self) -> None:
        from unittest.mock import Mock, patch

        from src.account import services
        from src.settings import BINANCE_API_KEY_SECRET_NAME, BINANCE_API_SECRET_SECRET_NAME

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
        store = {
            BINANCE_API_KEY_SECRET_NAME: "KEY123",
            BINANCE_API_SECRET_SECRET_NAME: "SECRET123",
        }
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
                secret_lookup=store.get,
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
