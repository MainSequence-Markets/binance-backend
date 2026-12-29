from __future__ import annotations

import unittest
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from binance_connectors.api.app.main import app
from binance_connectors.api.app.schemas import (
    ProjectConfigurationResponse,
)
from binance_connectors.holdings.services import AccountHoldingsRegistryError


class ApiAppTests(unittest.TestCase):
    @pytest.fixture(autouse=True)
    def _authenticated_client(self, local_caller) -> None:
        """Call the app as the caller the SDK's local request identity accepts."""
        self.caller = local_caller
        self.client = TestClient(app, headers=local_caller.headers)

    def test_discovery_config_returns_application_contract(self) -> None:
        mocked_response = ProjectConfigurationResponse(
            supported_component_providers=["ishares"],
            migrated_market_data_profiles=["1d/spot/all"],
        )
        with patch(
            "binance_connectors.api.app.routers.project_state.get_project_configuration",
            return_value=mocked_response,
        ):
            response = self.client.get("/v1/project-state/configuration")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), mocked_response.model_dump(mode="json"))

    def test_account_registration_rejects_stray_credential_fields_without_echo(self) -> None:
        response = self.client.post(
            "/v1/accounts",
            json={
                "environment": "paper",
                "credentials": {
                    "source": "managed",
                    "api_key_secret_name": "BINANCE_API_KEY",
                    "secret_key_secret_name": "BINANCE_SECRET_KEY",
                },
                "api_key": "raw-value-must-not-be-accepted",
            },
        )

        self.assertEqual(response.status_code, 422)
        self.assertNotIn("raw-value-must-not-be-accepted", response.text)

    def test_managed_credential_validation_errors_never_echo_values(self) -> None:
        for credentials in (
            {"source": "managed", "api_key": "PKSAMEVALUE1", "secret_key": "PKSAMEVALUE1"},
            {"source": "managed", "api_key": "PK WITH SPACE", "secret_key": "SKVALUE7788"},
            {
                "source": "managed",
                "api_key": "PKVALUE5566",
                "secret_key": "SKVALUE7788",
                "unexpected": "PKVALUE5566",
            },
            {"source": "managed", "api_key": "PKVALUE5566"},
        ):
            with self.subTest(fields=sorted(credentials)):
                response = self.client.post(
                    "/v1/accounts/registration/preflight",
                    json={"environment": "paper", "credentials": credentials},
                )

                self.assertEqual(response.status_code, 422)
                for value in ("PKSAMEVALUE1", "PK WITH SPACE", "SKVALUE7788", "PKVALUE5566"):
                    self.assertNotIn(value, response.text)
                for error in response.json()["detail"]:
                    self.assertEqual(set(error), {"loc", "msg", "type"})

    def test_rejected_binance_credentials_return_a_fixed_client_error(self) -> None:
        from binance_connectors.account.credentials import BinanceCredentialsRejectedError

        with patch(
            "binance_connectors.api.app.routers.accounts.preflight_account_registration",
            side_effect=BinanceCredentialsRejectedError(),
        ):
            response = self.client.post(
                "/v1/accounts/registration/preflight",
                json={
                    "environment": "live",
                    "credentials": {
                        "source": "managed",
                        "api_key": "PKVALUE5566",
                        "secret_key": "SKVALUE7788",
                    },
                },
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            {
                "code": "binance_credentials_rejected",
                "message": "Binance rejected the supplied credentials.",
                "retryable": False,
            },
        )

    def test_an_unavailable_key_secret_and_missing_keys_map_to_fixed_errors(self) -> None:
        from binance_connectors.account.credentials import AccountCredentialsMissingError
        from metatables import EncryptionError

        cases = (
            (
                EncryptionError(
                    "The Secret BINANCE_CONNECTORS_DATA_KEY cannot be read by this identity.",
                    code="secret_unavailable",
                    secret="BINANCE_CONNECTORS_DATA_KEY",
                ),
                503,
                "credential_key_unavailable",
            ),
            (AccountCredentialsMissingError("account-uid"), 409, "account_credentials_missing"),
        )
        for error, status, code in cases:
            with (
                self.subTest(code=code),
                patch(
                    "binance_connectors.api.app.routers.accounts.refresh_account",
                    side_effect=error,
                ),
            ):
                response = self.client.post("/v1/accounts/account-uid/actions/refresh")

                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["detail"]["code"], code)
                self.assertEqual(response.json()["detail"]["message"], str(error))

    def test_openapi_declares_credential_values_only_as_write_only_managed_fields(self) -> None:
        schemas = self.client.get("/openapi.json").json()["components"]["schemas"]
        declaring_schemas = {
            schema_name
            for schema_name, schema in schemas.items()
            if {"api_key", "secret_key"} & set(schema.get("properties", {}))
        }

        self.assertEqual(declaring_schemas, {"ManagedBinanceCredentials"})
        managed = schemas["ManagedBinanceCredentials"]["properties"]
        for field_name in ("api_key", "secret_key"):
            self.assertEqual(managed[field_name]["format"], "password")
            self.assertTrue(managed[field_name]["writeOnly"])
        response_properties = schemas["AccountResponse"]["properties"]
        self.assertNotIn("api_key", response_properties)
        self.assertNotIn("secret_key", response_properties)
        self.assertNotIn("api_key_fingerprint", response_properties)
        self.assertNotIn("api_key_secret_name", response_properties)
        self.assertIn("credential_source", response_properties)
        self.assertIn("credentials_stored", response_properties)
        self.assertFalse({name for name in schemas if name.startswith("SecretReference")})

    def test_account_registration_rejects_legacy_registry_relaxation(self) -> None:
        response = self.client.post(
            "/v1/accounts",
            json={
                "environment": "paper",
                "credentials": {
                    "source": "managed",
                    "api_key_secret_name": "BINANCE_API_KEY",
                    "secret_key_secret_name": "BINANCE_SECRET_KEY",
                },
                "register_missing_assets": False,
            },
        )

        self.assertEqual(response.status_code, 422)

    def test_account_registration_rejects_optional_initial_holdings_flag(self) -> None:
        response = self.client.post(
            "/v1/accounts",
            json={
                "environment": "paper",
                "credentials": {
                    "source": "managed",
                    "api_key_secret_name": "BINANCE_API_KEY",
                    "secret_key_secret_name": "BINANCE_SECRET_KEY",
                },
                "capture_initial_holdings": False,
            },
        )

        self.assertEqual(response.status_code, 422)

    def test_account_registration_identity_conflict_exposes_affected_asset(self) -> None:
        message = (
            "Binance asset identity mismatch for held position 'AAPL': the position references "
            "asset UUID 11111111-1111-4111-8111-111111111111, but the asset catalog returned "
            "'WRONG' with UUID 33333333-3333-4333-8333-333333333333."
        )
        with patch(
            "binance_connectors.api.app.routers.accounts.create_account_registration",
            side_effect=ValueError(message),
        ):
            response = self.client.post(
                "/v1/accounts",
                json={
                    "environment": "paper",
                    "credentials": {
                        "source": "managed",
                        "api_key": "pk-test",
                        "secret_key": "sk-test",
                    },
                },
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["message"], message)

    def test_holdings_registry_failure_returns_exact_assets(self) -> None:
        error = AccountHoldingsRegistryError(
            unresolved_symbols=["AAPL", "USDT"],
        )
        with patch(
            "binance_connectors.api.app.routers.holdings.capture_holdings", side_effect=error
        ):
            response = self.client.post(
                "/v1/accounts/account-uid/holdings/actions/capture",
                json={},
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "action_conflict")
        message = response.json()["detail"]["message"]
        self.assertIn("AAPL, USD", message)
        self.assertIn("No holdings snapshot was written", message)
