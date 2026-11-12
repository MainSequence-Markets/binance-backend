from __future__ import annotations

import pytest
from api.app.main import create_app
from api.app.schemas import (
    AccountRegistrationRequest,
    AssetRegistrationOperationResponse,
    AssetRegistrationPlanResponse,
    AssetRegistrationRequest,
    DerivedUniverseCreateRequest,
    ResourceCollection,
    ResourceDiscoveryResponse,
    UniverseCreateRequest,
    UniverseSourceCreateRequest,
    UniverseUpdateRequest,
)
from fastapi.testclient import TestClient
from msm.api.http import (
    BulkActionPreflightResponse,
    InMemoryOperationStore,
    ObservableOperation,
    ResourceDiscovery,
)
from msm.api.http import (
    ResourceCollection as MarketsResourceCollection,
)
from msm.api.http import (
    api_http_error as markets_api_http_error,
)
from pydantic import ValidationError

EXPECTED_CAPABILITY_OPERATIONS = {
    ("GET", "/health"),
    ("GET", "/v1/project-state/capabilities"),
    ("GET", "/v1/project-state/configuration"),
    ("GET", "/v1/assets"),
    ("GET", "/v1/assets/currencies"),
    ("GET", "/v1/assets/discovery"),
    ("POST", "/v1/assets/registration/plan"),
    ("POST", "/v1/assets/registration/execute"),
    ("POST", "/v1/assets/registration/operations"),
    ("GET", "/v1/assets/registration/operations/{operation_uid}"),
    ("GET", "/v1/assets/{asset_uid}"),
    ("GET", "/v1/accounts"),
    ("POST", "/v1/accounts"),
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
    ("POST", "/v1/accounts/{account_uid}/actions/sync"),
    ("GET", "/v1/accounts/{account_uid}/holdings"),
    ("GET", "/v1/accounts/{account_uid}/holdings/discovery"),
    ("GET", "/v1/accounts/{account_uid}/holdings/latest"),
    ("GET", "/v1/accounts/{account_uid}/holdings/latest/discovery"),
    ("POST", "/v1/accounts/{account_uid}/holdings/actions/capture/preflight"),
    ("POST", "/v1/accounts/{account_uid}/holdings/actions/capture"),
    ("GET", "/v1/accounts/{account_uid}/holdings/{holdings_set_uid}"),
    ("GET", "/v1/universe-sources"),
    ("POST", "/v1/universe-sources"),
    ("GET", "/v1/universe-sources/discovery"),
    ("GET", "/v1/universe-sources/{source_uid}"),
    ("PATCH", "/v1/universe-sources/{source_uid}"),
    ("DELETE", "/v1/universe-sources/{source_uid}"),
    ("POST", "/v1/universe-sources/{source_uid}/preview"),
    ("GET", "/v1/universes"),
    ("POST", "/v1/universes"),
    ("GET", "/v1/universes/discovery"),
    ("POST", "/v1/universes/run"),
    ("POST", "/v1/universes/lock"),
    ("POST", "/v1/universes/unlock"),
    ("POST", "/v1/universes/remove"),
    ("GET", "/v1/universes/{universe_uid}"),
    ("PATCH", "/v1/universes/{universe_uid}"),
    ("DELETE", "/v1/universes/{universe_uid}"),
    ("GET", "/v1/universes/{universe_uid}/assets"),
    ("GET", "/v1/derived-universes"),
    ("POST", "/v1/derived-universes"),
    ("GET", "/v1/derived-universes/discovery"),
    ("GET", "/v1/derived-universes/{derived_universe_uid}"),
    ("PATCH", "/v1/derived-universes/{derived_universe_uid}"),
    ("DELETE", "/v1/derived-universes/{derived_universe_uid}"),
    ("POST", "/v1/derived-universes/{derived_universe_uid}/materialize"),
    ("GET", "/v1/derived-universes/{derived_universe_uid}/assets"),
    ("GET", "/v1/derived-universes/{derived_universe_uid}/mappings"),
    ("GET", "/v1/market-data/bar-configurations"),
    ("POST", "/v1/market-data/bar-configurations"),
    ("GET", "/v1/market-data/bar-configurations/discovery"),
    ("GET", "/v1/market-data/bar-configurations/{configuration_uid}"),
    ("PATCH", "/v1/market-data/bar-configurations/{configuration_uid}"),
    ("DELETE", "/v1/market-data/bar-configurations/{configuration_uid}"),
    ("POST", "/v1/market-data/bar-configurations/{configuration_uid}/actions/resolve"),
    ("GET", "/v1/signal-jobs"),
    ("POST", "/v1/signal-jobs"),
    ("GET", "/v1/signal-jobs/discovery"),
    ("GET", "/v1/signal-jobs/{configuration_uid}"),
    ("PATCH", "/v1/signal-jobs/{configuration_uid}"),
    ("DELETE", "/v1/signal-jobs/{configuration_uid}"),
    ("POST", "/v1/signal-jobs/{configuration_uid}/actions/run"),
    ("POST", "/v1/signal-jobs/{configuration_uid}/actions/pause"),
    ("POST", "/v1/signal-jobs/{configuration_uid}/actions/resume"),
    ("POST", "/v1/signal-jobs/{configuration_uid}/actions/reconcile"),
    ("GET", "/v1/signal-jobs/{configuration_uid}/runs"),
    ("GET", "/v1/signal-jobs/{configuration_uid}/observations"),
    ("GET", "/v1/operations/job-runs/{job_run_uid}"),
    ("GET", "/v1/operations/{operation_uid}"),
    ("GET", "/v1/portfolio-rebalance-configurations"),
    ("POST", "/v1/portfolio-rebalance-configurations"),
    ("GET", "/v1/portfolio-rebalance-configurations/discovery"),
    ("GET", "/v1/portfolio-rebalance-configurations/{configuration_uid}"),
    ("PATCH", "/v1/portfolio-rebalance-configurations/{configuration_uid}"),
    ("DELETE", "/v1/portfolio-rebalance-configurations/{configuration_uid}"),
    ("GET", "/v1/portfolio-configurations"),
    ("POST", "/v1/portfolio-configurations"),
    ("GET", "/v1/portfolio-configurations/discovery"),
    ("GET", "/v1/portfolio-configurations/capabilities"),
    ("GET", "/v1/portfolio-configurations/{configuration_uid}"),
    ("PATCH", "/v1/portfolio-configurations/{configuration_uid}"),
    ("DELETE", "/v1/portfolio-configurations/{configuration_uid}"),
    ("POST", "/v1/portfolio-configurations/{configuration_uid}/actions/preflight"),
    ("POST", "/v1/portfolio-configurations/{configuration_uid}/actions/run"),
    ("GET", "/v1/portfolio-configurations/{configuration_uid}/runs"),
    ("GET", "/v1/portfolio-configurations/{configuration_uid}/accounting"),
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


def test_derived_universe_size_is_derived_from_live_eligibility() -> None:
    request = DerivedUniverseCreateRequest(
        name="Top USDT perpetuals",
        source_universe_uid="source-uid",
        target_type="usdm_perpetual",
        valuation_quote_asset_uid="quote-uid",
    )

    assert "target_size" not in request.model_dump()
    with pytest.raises(ValidationError, match="target_size"):
        DerivedUniverseCreateRequest(
            name="Top USDT perpetuals",
            source_universe_uid="source-uid",
            target_type="usdm_perpetual",
            target_size=25,
            valuation_quote_asset_uid="quote-uid",
        )


def test_health_and_discovery_work_without_platform_io(local_caller) -> None:
    with TestClient(create_app(attach_runtime=False), headers=local_caller.headers) as client:
        health = client.get("/health")
        asset_discovery = client.get("/v1/assets/discovery")
        account_discovery = client.get("/v1/accounts/discovery")
        holdings_discovery = client.get("/v1/accounts/example/holdings/discovery")
        source_discovery = client.get("/v1/universe-sources/discovery")
        universe_discovery = client.get("/v1/universes/discovery")
        bars_discovery = client.get("/v1/market-data/bar-configurations/discovery")

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert asset_discovery.status_code == 200
    assert asset_discovery.json()["contract"] == "command-center.resource_discovery@v1"
    assert asset_discovery.json()["resource"]["label"] == "Registered Binance assets"
    assert account_discovery.json()["resource"]["label"] == "Binance Accounts"
    assert holdings_discovery.json()["resource"]["label"] == "Account Holdings"
    assert source_discovery.json()["resource"]["label"] == "Binance Universe Sources"
    source_columns = {column["id"]: column for column in source_discovery.json()["list"]["columns"]}
    assert source_columns["excluded-currency-symbols"]["data_type"] == "list"
    assert universe_discovery.json()["resource"]["label"] == "Binance Asset Universes"
    universe_columns = {
        column["id"]: column for column in universe_discovery.json()["list"]["columns"]
    }
    assert universe_columns["is-locked"]["header"] == "Locked"
    assert universe_columns["is-locked"]["value_path"] == "is_locked"
    assert "is-active" not in universe_columns
    universe_actions = {
        action["id"]: action for action in universe_discovery.json()["bulk_actions"]
    }
    assert set(universe_actions) == {"run", "lock", "unlock", "remove"}
    assert all("preflight_endpoint" not in action for action in universe_actions.values())
    assert universe_actions["run"] == {
        "id": "run",
        "label": "Populate assets",
        "endpoint": "/v1/universes/run",
        "method": "POST",
        "selection_modes": ["explicit"],
        "options": [
            {
                "key": "execute",
                "type": "boolean",
                "default": True,
                "label": "Execute population",
                "description": (
                    "Register missing base-currency assets, replace the linked AssetCategory "
                    "membership, and publish current market-cap observations. Turn this off "
                    "for a read-only plan."
                ),
            }
        ],
        "tone": "primary",
    }
    assert universe_actions["lock"]["endpoint"] == "/v1/universes/lock"
    assert universe_actions["lock"]["tone"] == "warning"
    assert universe_actions["unlock"]["endpoint"] == "/v1/universes/unlock"
    assert universe_actions["remove"]["endpoint"] == "/v1/universes/remove"
    assert bars_discovery.json()["resource"]["label"] == "Binance Bar Configurations"
    assert asset_discovery.headers["cache-control"] == "private, max-age=0, must-revalidate"
    assert "Authorization" in asset_discovery.headers["vary"]
    ResourceDiscovery.model_validate(asset_discovery.json())
    ResourceDiscovery.model_validate(universe_discovery.json())


def test_local_vite_origins_can_reach_the_local_api(local_caller) -> None:
    with TestClient(create_app(attach_runtime=False)) as client:
        for origin in ("http://localhost:5174", "http://127.0.0.1:5174"):
            response = client.get("/health", headers={**local_caller.headers, "Origin": origin})
            assert response.status_code == 200
            assert response.headers["access-control-allow-origin"] == origin


def test_project_configuration_reads_collection_counts(monkeypatch) -> None:
    from api.app.services import project_state
    from api.app.services.common import collection_response

    monkeypatch.setattr(
        project_state,
        "list_accounts",
        lambda **_kwargs: collection_response(items=[], total=2, limit=1, offset=0),
    )
    monkeypatch.setattr(
        project_state,
        "list_assets",
        lambda **_kwargs: collection_response(items=[], total=3, limit=1, offset=0),
    )

    configuration = project_state.get_project_configuration(request_user_uid="user-1")

    assert configuration.registered_account_count == 2
    assert configuration.registered_asset_count == 3


def test_currency_asset_collection_includes_universe_owned_currency_rows(monkeypatch) -> None:
    from api.app.services import assets

    monkeypatch.setattr(
        assets,
        "_currency_asset_rows",
        lambda: [
            {
                "uid": "quote",
                "unique_identifier": "USDT__BINANCE",
                "asset_type": "currency",
                "display_symbol": "USDT",
                "binance_symbol": "USDT",
                "asset_family": "currency",
                "asset_kind": "currency",
            }
        ],
    )

    result = assets.list_currency_assets(limit=100, offset=0, search="usdt")

    assert result.page_info.total_items == 1
    assert result.items == [
        {
            "uid": "quote",
            "unique_identifier": "USDT__BINANCE",
            "asset_type": "currency",
            "display_symbol": "USDT",
            "binance_symbol": "USDT",
            "asset_family": "currency",
            "asset_kind": "currency",
        }
    ]


def test_http_contract_machinery_comes_from_ms_markets() -> None:
    from api.app.errors import api_http_error
    from api.app.services import assets

    assert issubclass(ResourceCollection, MarketsResourceCollection)
    assert issubclass(ResourceDiscoveryResponse, ResourceDiscovery)
    assert issubclass(AssetRegistrationOperationResponse, ObservableOperation)
    # The connector adds only its ownership refusal (ADR 0022); everything else is ms-markets'.
    for exc in (LookupError("missing"), ValueError("bad"), RuntimeError("down")):
        mine, markets = api_http_error(exc), markets_api_http_error(exc)
        assert (mine.status_code, mine.detail) == (markets.status_code, markets.detail)
    from src.account.ownership import AccountOwnedByAnotherError

    owned = api_http_error(AccountOwnedByAnotherError())
    assert (owned.status_code, owned.detail["code"]) == (409, "account_owned_by_another")
    assert isinstance(assets._OPERATIONS, InMemoryOperationStore)

    app = create_app(attach_runtime=False)
    shared_preflight_paths = {
        route.path
        for route in app.routes
        if getattr(route, "response_model", None) is BulkActionPreflightResponse
    }
    assert shared_preflight_paths == {
        "/v1/accounts/actions/remove/preflight",
        "/v1/accounts/actions/capture-holdings/preflight",
        "/v1/accounts/{account_uid}/holdings/actions/capture/preflight",
    }


def test_asset_registration_normalizes_exact_symbols() -> None:
    request = AssetRegistrationRequest(
        asset_class="spot",
        symbols=[" btcusdt ", "BTCUSDT", "ethusdt"],
    )

    assert request.symbols == ["BTCUSDT", "ETHUSDT"]


def test_account_registration_takes_the_credential_values_and_redacts_them() -> None:
    # ADR 0021: the API takes the key and the secret themselves, never a Secret name, and
    # nothing that renders the request shows them.
    from api.app.schemas import AccountResponse, AccountUpdateRequest

    request = AccountRegistrationRequest(
        account_family="spot", api_key="AKIAEXAMPLEKEY", api_secret="hunter2-secret"
    )

    assert request.environment == "live"
    assert request.api_key.get_secret_value() == "AKIAEXAMPLEKEY"
    for rendered in (repr(request), str(request), request.model_dump_json(), str(request.model_dump())):
        assert "AKIAEXAMPLEKEY" not in rendered
        assert "hunter2-secret" not in rendered
    with pytest.raises(ValidationError):
        AccountRegistrationRequest(
            account_family="spot",
            api_key_secret_name="KEY_REF",
            api_secret_secret_name="SECRET_REF",
        )
    with pytest.raises(ValidationError):
        AccountRegistrationRequest(account_family="spot", api_key="k")
    with pytest.raises(ValidationError, match="together"):
        AccountUpdateRequest(api_key="k")
    assert AccountUpdateRequest(api_key="k", api_secret="s").model_dump(exclude_unset=True).keys() == {
        "api_key",
        "api_secret",
    }
    assert not {name for name in AccountResponse.model_fields if "secret" in name}
    assert {"api_key_fingerprint", "has_credentials", "credentials_updated_at", "credentials_updated_by_user_uid"} <= set(
        AccountResponse.model_fields
    )


def test_account_registration_route_hands_the_values_to_the_service_and_returns_none(
    monkeypatch, local_caller
) -> None:
    from types import SimpleNamespace

    from api.app.services import accounts

    from src.account.services import BinanceCredentials

    captured: dict[str, object] = {}

    def register(**kwargs):
        captured.update(kwargs)
        # Markets' account row and the detail values written, credentials as whether set.
        return SimpleNamespace(
            account={
                "uid": "account-1",
                "unique_identifier": "fp__BINANCE",
                "account_name": "Treasury",
                "is_paper": False,
                "account_is_active": True,
            },
            detail={
                "api_key": True,
                "api_secret": True,
                "api_key_fingerprint": "fp",
                "credentials_updated_by_user_uid": kwargs["acting_user_uid"],
            },
        )

    def no_read_back(*args, **kwargs):
        raise AssertionError("A registration answers without reading the account back.")

    monkeypatch.setattr(accounts, "register_binance_account", register)
    monkeypatch.setattr(accounts, "get_account", no_read_back)
    monkeypatch.setattr(accounts, "_get_account_row", no_read_back)
    monkeypatch.setattr(accounts, "_stored_detail_row", no_read_back)

    with TestClient(create_app(attach_runtime=False)) as client:
        created = client.post(
            "/v1/accounts",
            json={"account_name": "Treasury", "api_key": "AKIAEXAMPLEKEY", "api_secret": "hunter2-secret"},
            headers=local_caller.headers,
        )
        rejected = client.post(
            "/v1/accounts",
            json={"api_key_secret_name": "K", "api_secret_secret_name": "S"},
            headers=local_caller.headers,
        )
        half = client.patch(
            "/v1/accounts/account-1", json={"api_key": "only-the-key"}, headers=local_caller.headers
        )

    assert created.status_code == 201, created.text
    credentials = captured["credentials"]
    assert isinstance(credentials, BinanceCredentials)
    assert (credentials.api_key, credentials.api_secret) == ("AKIAEXAMPLEKEY", "hunter2-secret")
    # Locally no request works for a requester, so the write is recorded against the caller.
    assert captured["acting_user_uid"] == local_caller.uid
    assert "AKIAEXAMPLEKEY" not in created.text and "hunter2-secret" not in created.text
    assert created.json()["has_credentials"] is True
    assert created.json()["api_key_fingerprint"] == "fp"
    assert created.json()["account_family"] == "spot"
    assert created.json()["credentials_updated_by_user_uid"] == local_caller.uid
    assert rejected.status_code == 422
    assert half.status_code == 422


def test_acting_user_is_the_requester_when_present_else_the_caller(monkeypatch) -> None:
    from types import SimpleNamespace

    from api.app import identity

    monkeypatch.setattr(identity.User, "get_requester", classmethod(lambda cls: SimpleNamespace(uid="person-1")))
    monkeypatch.setattr(identity, "request_user_uid", lambda: "caller-1")
    assert identity.acting_user_uid() == "person-1"
    monkeypatch.setattr(identity.User, "get_requester", classmethod(lambda cls: None))
    assert identity.acting_user_uid() == "caller-1"


def test_credential_failures_reach_the_client_sanitized(monkeypatch, local_caller) -> None:
    from api.app.services import accounts

    from src.account.services import CredentialsUnavailableError

    def refresh(uid, **kwargs):
        raise CredentialsUnavailableError("Cannot decrypt api_key: Secret BINANCE_CONNECTORS_DATA_KEY")

    monkeypatch.setattr(accounts, "refresh_account_registration", refresh)
    from api.app.routers import accounts as router

    monkeypatch.setattr(router, "refresh_account_registration", refresh)
    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.post("/v1/accounts/account-1/actions/refresh", headers=local_caller.headers)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "dependency_unavailable"
    assert "BINANCE_CONNECTORS_DATA_KEY" not in response.text


def test_universe_source_normalizes_explicit_currency_exclusions() -> None:
    request = UniverseSourceCreateRequest(
        name="Top 10 excluding coins",
        top_n=10,
        excluded_currency_symbols=[" xrp ", "DOGE", "xrp"],
    )

    assert request.excluded_currency_symbols == ["DOGE", "XRP"]


def test_universe_creation_owns_its_market_cap_recipe() -> None:
    request = UniverseCreateRequest(
        name="Top 10 crypto",
        top_n=10,
        excluded_currency_symbols=[" xrp ", "DOGE", "xrp"],
    )

    assert request.model_dump() == {
        "name": "Top 10 crypto",
        "source_kind": "market_cap",
        "provider": "coinlore",
        "top_n": 10,
        "denomination": "USD",
        "exclude_stablecoins": True,
        "excluded_currency_symbols": ["DOGE", "XRP"],
    }
    with pytest.raises(ValidationError):
        UniverseCreateRequest.model_validate(
            {"source_uid": "internal-source", "display_name": "Old two-step flow"}
        )


def test_universe_creation_service_forwards_the_complete_recipe(monkeypatch) -> None:
    from api.app.services import universes

    request = UniverseCreateRequest(
        name="Top 25 crypto",
        top_n=25,
        excluded_currency_symbols=["DOGE", "XRP"],
    )
    expected = {"uid": "universe-1"}
    captured: dict[str, object] = {}

    def create_market_cap_asset_universe(**kwargs):
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(
        universes,
        "create_market_cap_asset_universe",
        create_market_cap_asset_universe,
    )

    assert universes.create_universe(request) is expected
    assert captured == request.model_dump()


def test_universe_source_creation_serializes_domain_row(monkeypatch, local_caller) -> None:
    import datetime as dt
    import uuid

    from api.app.services import universe_sources

    from src.universes.sources import UniverseSource

    source_uid = uuid.uuid4()
    now = dt.datetime(2026, 9, 13, tzinfo=dt.timezone.utc)
    monkeypatch.setattr(
        universe_sources,
        "create_universe_source",
        lambda **_kwargs: UniverseSource(
            uid=source_uid,
            name="Top 10 crypto",
            source_kind="market_cap",
            provider="coinlore",
            top_n=10,
            denomination="USD",
            exclude_stablecoins=True,
            excluded_currency_symbols=("USDT",),
            enabled=True,
            created_at=now,
            updated_at=now,
        ),
    )

    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.post(
            "/v1/universe-sources",
            json={"name": "Top 10 crypto", "top_n": 10},
            headers=local_caller.headers,
        )

    assert response.status_code == 201
    assert response.json()["uid"] == str(source_uid)
    assert response.json()["excluded_currency_symbols"] == ["USDT"]


def test_universe_update_exposes_locked_not_active() -> None:
    assert UniverseUpdateRequest(is_locked=True).model_dump(exclude_unset=True) == {
        "is_locked": True
    }
    with pytest.raises(ValidationError):
        UniverseUpdateRequest.model_validate({"is_active": False})


def test_dependency_errors_are_sanitized(monkeypatch, local_caller) -> None:
    from api.app.routers import accounts

    monkeypatch.setattr(
        accounts,
        "list_accounts",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("SECRET provider detail")),
    )
    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.get("/v1/accounts", headers=local_caller.headers)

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


def test_universe_update_accepts_normalized_stablecoin_membership() -> None:
    request = UniverseUpdateRequest(currency_symbols=[" usdt ", "USDC", "usdt"])

    assert request.model_dump(exclude_unset=True) == {"currency_symbols": ["USDC", "USDT"]}


def test_currency_picker_reads_only_stablecoin_universe_membership(monkeypatch) -> None:
    from types import SimpleNamespace

    from api.app.services import assets

    import src.universes as universes

    monkeypatch.setattr(
        universes,
        "get_stablecoin_asset_universe",
        lambda: SimpleNamespace(uid="stablecoin-universe"),
    )
    monkeypatch.setattr(
        universes,
        "list_asset_universe_assets",
        lambda _uid: [
            {
                "uid": "quote",
                "unique_identifier": "USDT__BINANCE",
                "asset_type": "currency",
            }
        ],
    )

    assert assets._currency_asset_rows() == [
        {
            "uid": "quote",
            "unique_identifier": "USDT__BINANCE",
            "asset_type": "currency",
            "display_symbol": "USDT",
            "binance_symbol": "USDT",
            "asset_family": "currency",
            "asset_kind": "currency",
        }
    ]


def test_api_startup_only_attaches_runtime(monkeypatch, local_caller) -> None:
    import src.universes as universes
    from src.assets import msm_runtime

    calls: list[str] = []
    monkeypatch.setattr(
        msm_runtime,
        "create_api_markets_runtime",
        lambda: calls.append("runtime"),
    )
    monkeypatch.setattr(
        universes,
        "ensure_stablecoin_asset_universe",
        lambda: (_ for _ in ()).throw(
            AssertionError("API startup must not mutate stablecoin resources.")
        ),
    )

    with TestClient(create_app()) as client:
        assert client.get("/health", headers=local_caller.headers).status_code == 200

    assert calls == ["runtime"]
