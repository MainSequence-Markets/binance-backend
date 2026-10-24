"""The Binance Connectors API authenticates every caller through the SDK request identity."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256

import pytest
from api.app.identity import request_user_uid
from api.app.main import create_app
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from mainsequence.server.caller_assertions import ASSERTION_HEADER, CallerAssertionUnavailable
from mainsequence.server.fastapi import install_request_identity

# The platform launcher and the SDK treat a process with any of these set as hosted.
HOSTED_MARKERS = (
    "APP_NAME",
    "FASTAPI_PUBLIC_BASE_URL",
    "MAINSEQUENCE_CALLER_ASSERTION_ISSUER",
    "MAINSEQUENCE_CALLER_ASSERTION_JWKS_URL",
)
# The default caller of the local_caller and hosted_caller fixtures (tests/conftest.py).
CALLER_UID = "33333333-3333-4333-8333-333333333333"
OTHER_UID = "66666666-6666-4666-8666-666666666666"
LOCAL_SITE_ORIGIN = "http://127.0.0.1:5174"
UNAUTHENTICATED = {
    "detail": {
        "code": "unauthenticated",
        "message": "The request has no authenticated caller.",
        "retryable": False,
    }
}


def launcher_check(app: FastAPI, *, public_ingress: tuple[tuple[str, str], ...]) -> None:
    """The check the platform's FastAPI launcher runs before it serves an application.

    A copy of PodDeploymentOrchestrator's ``fastapi_auth.require_request_identity`` (3057764).
    The launcher does not import the SDK; it compares the application's declaration with the
    deployment's own mode and ``FASTAPI_PUBLIC_INGRESS`` routes.
    """

    declaration = getattr(app.state, "mainsequence_request_identity", None)
    if not isinstance(declaration, dict) or declaration.get("installed") is not True:
        raise RuntimeError("Application request identity is not installed.")
    hosted = any(os.environ.get(name) for name in HOSTED_MARKERS)
    expected_mode = os.environ.get("MAINSEQUENCE_CALLER_AUTH_MODE") or (
        "assertion" if hosted else "local"
    )
    if (
        expected_mode not in {"assertion", "local"}
        or (hosted and expected_mode != "assertion")
        or declaration.get("mode") != expected_mode
    ):
        raise RuntimeError("Application caller authentication mode conflicts with deployment.")
    if declaration.get("public_ingress") != tuple(public_ingress):
        raise RuntimeError("Application caller public-ingress policy conflicts with deployment.")


def caller_probe(app: FastAPI) -> list[str]:
    """Mount a route that reports the caller the application resolves."""

    resolved: list[str] = []

    @app.get("/test/caller")
    def caller(request: Request) -> dict[str, str | None]:
        uid = request_user_uid()
        resolved.append(uid)
        return {"uid": uid, "authorization": request.headers.get("authorization")}

    return resolved


@dataclass
class Callers:
    """Credentials of the default caller and of any other user, in one mode."""

    headers: dict[str, str]
    headers_for: Callable[[str], dict[str, str]]


@pytest.fixture(params=["local", "hosted"])
def callers(request: pytest.FixtureRequest) -> Callers:
    if request.param == "local":
        local = request.getfixturevalue("local_caller")
        return Callers(headers=local.headers, headers_for=local.headers_for)
    hosted = request.getfixturevalue("hosted_caller")
    return Callers(headers=hosted.headers(), headers_for=hosted.headers_for)


def test_local_launch_declares_local_request_identity(clean_identity_environment) -> None:
    app = create_app(attach_runtime=False)

    assert app.state.mainsequence_request_identity == {
        "installed": True,
        "mode": "local",
        "public_ingress": (),
    }
    launcher_check(app, public_ingress=())


def test_hosted_deployment_declares_assertion_request_identity(hosted_caller) -> None:
    app = create_app(attach_runtime=False)

    assert app.state.mainsequence_request_identity == {
        "installed": True,
        "mode": "assertion",
        "public_ingress": (),
    }
    launcher_check(app, public_ingress=())


def test_deployment_markers_select_assertion_mode_without_the_mode_variable(
    hosted_caller, monkeypatch
) -> None:
    monkeypatch.delenv("MAINSEQUENCE_CALLER_AUTH_MODE")

    app = create_app(attach_runtime=False)

    assert app.state.mainsequence_request_identity["mode"] == "assertion"
    launcher_check(app, public_ingress=())


@pytest.mark.parametrize("marker", HOSTED_MARKERS)
def test_a_deployment_marker_without_trust_configuration_fails_creation(
    clean_identity_environment, monkeypatch, marker
) -> None:
    value = OTHER_UID if marker == "APP_NAME" else "https://backend.example.test/"
    monkeypatch.setenv(marker, value)

    with pytest.raises(CallerAssertionUnavailable):
        create_app(attach_runtime=False)


def test_a_hosted_deployment_cannot_select_local_mode(hosted_caller, monkeypatch) -> None:
    monkeypatch.setenv("MAINSEQUENCE_CALLER_AUTH_MODE", "local")

    with pytest.raises(RuntimeError, match="caller authentication mode"):
        create_app(attach_runtime=False)


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ("[]", ()),
        (json.dumps([{"method": "GET", "path": "/health"}]), (("GET", "/health"),)),
    ],
)
def test_public_ingress_is_exactly_what_the_deployment_declares(
    hosted_caller, monkeypatch, declared, expected
) -> None:
    monkeypatch.setenv("FASTAPI_PUBLIC_INGRESS", declared)

    app = create_app(attach_runtime=False)

    assert app.state.mainsequence_request_identity["public_ingress"] == expected
    launcher_check(app, public_ingress=expected)
    with TestClient(app) as client:
        anonymous_health = client.get("/health", headers={"X-Public-Ingress": "1"})
        anonymous_capabilities = client.get(
            "/v1/project-state/capabilities", headers={"X-Public-Ingress": "1"}
        )
    assert anonymous_health.status_code == (200 if expected else 401)
    assert anonymous_capabilities.status_code == 401


def test_a_public_route_that_needs_a_caller_refuses_an_anonymous_request(
    hosted_caller, monkeypatch
) -> None:
    from api.app.routers import project_state

    monkeypatch.setenv(
        "FASTAPI_PUBLIC_INGRESS",
        json.dumps([{"method": "GET", "path": "/v1/project-state/configuration"}]),
    )
    monkeypatch.setattr(
        project_state,
        "get_project_configuration",
        lambda **_kwargs: pytest.fail("an anonymous request must not read the configuration"),
    )

    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.get(
            "/v1/project-state/configuration", headers={"X-Public-Ingress": "1"}
        )

    assert response.status_code == 401
    assert response.json() == UNAUTHENTICATED


def test_each_created_application_installs_request_identity_exactly_once(
    clean_identity_environment,
) -> None:
    first, second = create_app(attach_runtime=False), create_app(attach_runtime=False)

    assert first is not second
    for app in (first, second):
        assert app.state.mainsequence_request_identity["installed"] is True
        with pytest.raises(RuntimeError, match="already installed"):
            install_request_identity(app)


def test_the_deployed_application_verifies_callers_inside_cors() -> None:
    from api.app.main import app as deployed

    assert deployed.state.mainsequence_request_identity["installed"] is True
    assert [
        f"{middleware.cls.__module__}.{middleware.cls.__name__}"
        for middleware in deployed.user_middleware
    ] == [
        "starlette.middleware.cors.CORSMiddleware",
        "mainsequence.server.fastapi._RequestIdentityMiddleware",
        "starlette.middleware.base.BaseHTTPMiddleware",
    ]


def test_hosted_caller_is_the_subject_of_the_signed_assertion(hosted_caller) -> None:
    app = create_app(attach_runtime=False)
    resolved = caller_probe(app)

    with TestClient(app) as client:
        response = client.get(
            "/test/caller",
            headers={**hosted_caller.headers(), "X-User-UID": OTHER_UID},
        )

    assert response.status_code == 200
    assert response.json()["uid"] == hosted_caller.uid
    assert resolved == [hosted_caller.uid]


def test_local_caller_is_the_user_of_the_bearer_token(local_caller) -> None:
    app = create_app(attach_runtime=False)
    resolved = caller_probe(app)

    with TestClient(app) as client:
        response = client.get("/test/caller", headers=local_caller.headers)

    assert response.status_code == 200
    assert response.json() == {"uid": local_caller.uid, "authorization": None}
    assert resolved == [local_caller.uid]
    assert local_caller.authorizations == [local_caller.headers["Authorization"]]


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "uid_header_only",
        "not_a_token",
        "unpublished_key",
        "other_release",
        "other_environment",
        "expired",
        "numeric_user_id",
        "bearer_token_only",
        "without_caller_facts",
        "lists_teams",
    ],
)
def test_hosted_requests_without_a_valid_assertion_never_reach_a_handler(
    hosted_caller, case
) -> None:
    now = int(time.time())
    if case == "missing":
        headers = {}
    elif case == "uid_header_only":
        headers = {"X-User-UID": hosted_caller.uid}
    elif case == "not_a_token":
        headers = {ASSERTION_HEADER: "not-a-token"}
    elif case == "unpublished_key":
        headers = {ASSERTION_HEADER: hosted_caller.forge()}
    elif case == "other_release":
        headers = hosted_caller.headers(resource_release_uid=OTHER_UID)
    elif case == "other_environment":
        headers = hosted_caller.headers(organization_environment_uid=OTHER_UID)
    elif case == "expired":
        headers = hosted_caller.headers(iat=now - 600, nbf=now - 600, exp=now - 480)
    elif case == "numeric_user_id":
        headers = {**hosted_caller.headers(), "X-User-ID": "7"}
    elif case == "without_caller_facts":
        # The assertion shape before mainsequence 9.0.18: no admin flag.
        headers = hosted_caller.headers(omit=("is_organization_admin",))
    elif case == "lists_teams":
        # The 9.0.18-9.0.31 shape: since 9.0.32 an assertion that lists teams is refused.
        headers = hosted_caller.headers(team_uids=[CALLER_UID])
    else:
        headers = {"Authorization": "Bearer local-session-token"}
    app = create_app(attach_runtime=False)
    resolved = caller_probe(app)

    with TestClient(app) as client:
        statuses = [
            client.get("/test/caller", headers=headers).status_code,
            client.get("/health", headers=headers).status_code,
        ]

    assert statuses == [401, 401]
    assert resolved == []


def test_hosted_requests_get_503_while_caller_keys_are_unavailable(hosted_caller) -> None:
    hosted_caller.keys_available = False
    app = create_app(attach_runtime=False)
    resolved = caller_probe(app)

    with TestClient(app) as client:
        response = client.get("/test/caller", headers=hosted_caller.headers())

    assert response.status_code == 503
    assert resolved == []


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "uid_header_only",
        "basic_scheme",
        "token_the_backend_rejects",
        "conflicting_uid_header",
        "numeric_user_id",
        "caller_assertion_only",
    ],
)
def test_local_requests_without_a_valid_bearer_token_never_reach_a_handler(
    local_caller, case
) -> None:
    headers = {
        "missing": {},
        "uid_header_only": {"X-User-UID": local_caller.uid},
        "basic_scheme": {"Authorization": "Basic dGVzdDp0ZXN0"},
        # Forged, expired or issued by another backend: users/me answers 401 for all of them.
        "token_the_backend_rejects": {"Authorization": "Bearer expired-session-token"},
        "conflicting_uid_header": {**local_caller.headers, "X-User-UID": OTHER_UID},
        "numeric_user_id": {**local_caller.headers, "X-User-ID": "7"},
        "caller_assertion_only": {ASSERTION_HEADER: "a-platform-caller-assertion"},
    }[case]
    app = create_app(attach_runtime=False)
    resolved = caller_probe(app)

    with TestClient(app) as client:
        statuses = [
            client.get("/test/caller", headers=headers).status_code,
            client.get("/health", headers=headers).status_code,
        ]

    assert statuses == [401, 401]
    assert resolved == []


def test_local_requests_get_503_while_the_backend_cannot_authenticate(
    local_caller, monkeypatch
) -> None:
    app = create_app(attach_runtime=False)
    resolved = caller_probe(app)

    with TestClient(app) as client:
        local_caller.backend_status = 502
        backend_failing = client.get("/test/caller", headers=local_caller.headers)
        monkeypatch.delenv("MAINSEQUENCE_ENDPOINT")
        backend_unset = client.get("/test/caller", headers=local_caller.headers)

    assert (backend_failing.status_code, backend_unset.status_code) == (503, 503)
    assert resolved == []


def test_every_route_refuses_a_request_without_a_caller(callers) -> None:
    app = create_app(attach_runtime=False)
    operations = sorted(
        (method, route.path.replace("{", "").replace("}", ""))
        for route in app.routes
        for method in (getattr(route, "methods", None) or ())
    )

    with TestClient(app) as client:
        refused = {
            (method, path): client.request(method, path).status_code
            for method, path in operations
        }

    assert len(refused) > 90
    assert ("GET", "/health") in refused
    assert ("GET", "/openapi.json") in refused
    assert set(refused.values()) == {401}


def test_project_configuration_reports_the_verified_caller(callers, monkeypatch) -> None:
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

    with TestClient(create_app(attach_runtime=False)) as client:
        caller = client.get("/v1/project-state/configuration", headers=callers.headers)
        other = client.get(
            "/v1/project-state/configuration", headers=callers.headers_for(OTHER_UID)
        )

    assert caller.status_code == 200
    assert caller.json()["request_user_uid"] == CALLER_UID
    assert caller.json()["registered_account_count"] == 2
    assert other.status_code == 200
    assert other.json()["request_user_uid"] == OTHER_UID


def test_discovery_etag_is_scoped_to_the_verified_caller(callers) -> None:
    app = create_app(attach_runtime=False)
    path = "/v1/assets/discovery"

    with TestClient(app) as client:
        first = client.get(path, headers=callers.headers)
        again = client.get(path, headers=callers.headers)
        other = client.get(path, headers=callers.headers_for(OTHER_UID))

    caller_digest = sha256(f"{app.version}:{path}:{CALLER_UID}".encode()).hexdigest()
    other_digest = sha256(f"{app.version}:{path}:{OTHER_UID}".encode()).hexdigest()
    assert [first.status_code, again.status_code, other.status_code] == [200, 200, 200]
    assert first.headers["etag"] == again.headers["etag"] == f'"{caller_digest}"'
    assert other.headers["etag"] == f'"{other_digest}"'
    assert first.headers["cache-control"] == "private, max-age=0, must-revalidate"
    assert first.headers["vary"] == "Authorization, X-Resource-Release-UID"


def test_an_options_request_reaches_discovery_without_a_caller(callers) -> None:
    app = create_app(attach_runtime=False)
    path = "/v1/assets/discovery"

    with TestClient(app) as client:
        response = client.options(path)

    anonymous_digest = sha256(f"{app.version}:{path}:anonymous".encode()).hexdigest()
    assert response.status_code == 405
    assert response.headers["etag"] == f'"{anonymous_digest}"'


def test_asset_registration_operations_belong_to_their_verified_caller(
    callers, monkeypatch
) -> None:
    from api.app.schemas import AssetRegistrationPlanResponse
    from api.app.services import assets

    monkeypatch.setattr(
        assets,
        "plan_assets",
        lambda request: AssetRegistrationPlanResponse(
            request=request, can_register=True, results=[], blockers=[]
        ),
    )
    body = {"action": "plan", "request": {"asset_class": "spot", "symbols": ["BTCUSDT"]}}

    with TestClient(create_app(attach_runtime=False)) as client:
        anonymous_start = client.post("/v1/assets/registration/operations", json=body)
        started = client.post(
            "/v1/assets/registration/operations", json=body, headers=callers.headers
        )
        path = f"/v1/assets/registration/operations/{started.json()['operation_uid']}"
        owner = client.get(path, headers=callers.headers)
        other = client.get(path, headers=callers.headers_for(OTHER_UID))
        anonymous = client.get(path)

    assert anonymous_start.status_code == 401
    assert started.status_code == 202
    assert owner.status_code == 200
    assert owner.json()["status"] == "succeeded"
    assert other.status_code == 404
    assert anonymous.status_code == 401


def test_an_allowed_browser_origin_can_read_a_rejection(local_caller) -> None:
    with TestClient(create_app(attach_runtime=False)) as client:
        rejected = client.get("/health", headers={"Origin": LOCAL_SITE_ORIGIN})
        preflight = client.options(
            "/v1/assets/discovery",
            headers={
                "Origin": LOCAL_SITE_ORIGIN,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        accepted = client.get(
            "/health", headers={**local_caller.headers, "Origin": LOCAL_SITE_ORIGIN}
        )
        elsewhere = client.get("/health", headers={"Origin": "https://elsewhere.example.test"})

    assert rejected.status_code == 401
    assert rejected.headers["access-control-allow-origin"] == LOCAL_SITE_ORIGIN
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == LOCAL_SITE_ORIGIN
    assert "authorization" in preflight.headers["access-control-allow-headers"].lower()
    assert accepted.status_code == 200
    assert accepted.headers["access-control-allow-origin"] == LOCAL_SITE_ORIGIN
    assert elsewhere.status_code == 401
    assert "access-control-allow-origin" not in elsewhere.headers


def test_a_route_without_a_bound_caller_is_unauthenticated() -> None:
    with pytest.raises(HTTPException) as error:
        request_user_uid()

    assert error.value.status_code == 401
    assert {"detail": error.value.detail} == UNAUTHENTICATED
