from __future__ import annotations

from api.app.main import create_app
from api.app.schemas import (
    AccountRegistrationRequest,
    AssetRegistrationPlanResponse,
    AssetRegistrationRequest,
)
from fastapi.testclient import TestClient
from pydantic import ValidationError

EXPECTED_CAPABILITY_OPERATIONS = {
    ("GET", "/health"),
    ("GET", "/v1/project-state/capabilities"),
    ("GET", "/v1/project-state/configuration"),
    ("GET", "/v1/assets"),
    ("GET", "/v1/assets/discovery"),
    ("POST", "/v1/assets/registration/plan"),
    ("POST", "/v1/assets/registration/execute"),
    ("POST", "/v1/assets/registration/operations"),
    ("GET", "/v1/assets/registration/operations/{operation_uid}"),
    ("GET", "/v1/assets/{asset_uid}"),
    ("GET", "/v1/accounts"),
    ("POST", "/v1/accounts"),
    ("GET", "/v1/accounts/secret-references"),
    ("GET", "/v1/accounts/discovery"),
    ("POST", "/v1/accounts/registration/preflight"),
    ("POST", "/v1/accounts/actions/remove/preflight"),
    ("POST", "/v1/accounts/actions/remove"),
    ("POST", "/v1/accounts/actions/capture-holdings/preflight"),
    ("POST", "/v1/accounts/actions/capture-holdings"),
    ("GET", "/v1/accounts/{account_uid}"),
    ("PATCH", "/v1/accounts/{account_uid}"),
    ("DELETE", "/v1/accounts/{account_uid}"),
    ("POST", "/v1/accounts/{account_uid}/actions/refresh"),
    ("GET", "/v1/accounts/{account_uid}/holdings"),
    ("GET", "/v1/accounts/{account_uid}/holdings/discovery"),
    ("GET", "/v1/accounts/{account_uid}/holdings/latest"),
    ("GET", "/v1/accounts/{account_uid}/holdings/latest/discovery"),
    ("POST", "/v1/accounts/{account_uid}/holdings/actions/capture/preflight"),
    ("POST", "/v1/accounts/{account_uid}/holdings/actions/capture"),
    ("GET", "/v1/accounts/{account_uid}/holdings/{holdings_set_uid}"),
}


def test_api_exposes_alpaca_compatible_core_route_structure() -> None:
    app = create_app(attach_runtime=False)
    operations = {
        (method, route.path)
        for route in app.routes
        if route.path == "/health" or route.path.startswith("/v1/")
        for method in (route.methods or set())
    }

    assert operations == EXPECTED_CAPABILITY_OPERATIONS


def test_health_and_discovery_work_without_platform_io() -> None:
    with TestClient(create_app(attach_runtime=False)) as client:
        health = client.get("/health")
        discovery = client.get("/v1/assets/discovery")

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert discovery.status_code == 200
    assert discovery.json()["contract"] == "command-center.resource_discovery@v1"
    assert discovery.headers["cache-control"] == "private, max-age=0, must-revalidate"
    assert "Authorization" in discovery.headers["vary"]


def test_asset_registration_normalizes_exact_symbols() -> None:
    request = AssetRegistrationRequest(
        asset_class="spot",
        symbols=[" btcusdt ", "BTCUSDT", "ethusdt"],
    )

    assert request.symbols == ["BTCUSDT", "ETHUSDT"]


def test_account_registration_accepts_secret_references_only() -> None:
    request = AccountRegistrationRequest(
        account_family="spot",
        api_key_secret_name="BINANCE_API_KEY_PROD",
        api_secret_secret_name="BINANCE_API_SECRET_PROD",
    )

    assert request.environment == "live"
    assert "api_key" not in request.model_dump()
    assert "api_secret" not in request.model_dump()
    try:
        AccountRegistrationRequest(
            account_family="spot",
            api_key_secret_name="KEY_REF",
            api_secret_secret_name="SECRET_REF",
            api_key="raw-key",
        )
    except ValidationError:
        pass
    else:
        raise AssertionError("Raw credential fields must be rejected by the HTTP schema.")


def test_dependency_errors_are_sanitized(monkeypatch) -> None:
    from api.app.routers import accounts

    monkeypatch.setattr(
        accounts,
        "list_accounts",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("SECRET provider detail")),
    )
    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.get("/v1/accounts")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "dependency_unavailable"
    assert "SECRET provider detail" not in response.text


def test_registration_operation_is_owner_scoped_and_observable(monkeypatch) -> None:
    from api.app.services import assets

    request = AssetRegistrationRequest(asset_class="spot", symbols=["BTC/USDT"])
    monkeypatch.setattr(
        assets,
        "plan_assets",
        lambda value: AssetRegistrationPlanResponse(
            request=value,
            can_register=True,
            results=[],
            blockers=[],
        ),
    )

    operation = assets.start_operation(action="plan", request=request, owner_uid="user-a")
    assets.run_operation(operation.operation_uid, action="plan", request=request)
    completed = assets.get_operation(operation.operation_uid, owner_uid="user-a")

    assert completed.status == "succeeded"
    assert completed.result is not None
    try:
        assets.get_operation(operation.operation_uid, owner_uid="user-b")
    except LookupError:
        pass
    else:
        raise AssertionError("Operation polling must be scoped to the request user UID.")
