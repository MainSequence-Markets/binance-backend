"""Callers for the Binance Connectors API's request identity.

`local_caller` is the local launch: a direct Bearer token that the SDK checks against
`MAINSEQUENCE_ENDPOINT/api/v1/users/me/`, served here by a loopback stand-in for the backend.
`hosted_caller` is a hosted deployment: the environment the platform gives a FastAPI release of
this API, and caller assertions signed by a test Ed25519 key. Only key discovery is replaced; the
SDK verifier still reads its issuer, key URL, release and Environment from the environment.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519

from mainsequence.server.caller_assertions import (
    ASSERTION_HEADER,
    ASSERTION_TYPE,
    CallerAssertionVerifier,
)

CALLER_UID = "33333333-3333-4333-8333-333333333333"
LOCAL_TOKEN = "local-session-token"
RELEASE_UID = "44444444-4444-4444-8444-444444444444"
ENVIRONMENT_UID = "55555555-5555-4555-8555-555555555555"
ISSUER = "https://backend.example.test"
KEY_ID = "test-caller-key"

# Any of these makes the SDK and the platform launcher treat the process as hosted.
HOSTED_MARKERS = (
    "APP_NAME",
    "FASTAPI_PUBLIC_BASE_URL",
    "MAINSEQUENCE_CALLER_ASSERTION_ISSUER",
    "MAINSEQUENCE_CALLER_ASSERTION_JWKS_URL",
)
IDENTITY_ENVIRONMENT = (
    *HOSTED_MARKERS,
    "MAINSEQUENCE_CALLER_AUTH_MODE",
    "MAINSEQUENCE_ORGANIZATION_ENVIRONMENT_UID",
    "FASTAPI_PUBLIC_INGRESS",
    "MAINSEQUENCE_ENDPOINT",
)
# What the backend sets on a FastAPI deployment of this API, whose workflow declaration has no
# public_ingress (tdag-django run_knative_fastapi and caller_runtime_environment).
HOSTED_ENVIRONMENT = {
    "FASTAPI_PUBLIC_BASE_URL": "https://binance-connectors-api.example.test",
    "FASTAPI_PUBLIC_INGRESS": "[]",
    "APP_NAME": RELEASE_UID,
    "MAINSEQUENCE_CALLER_AUTH_MODE": "assertion",
    "MAINSEQUENCE_CALLER_ASSERTION_ISSUER": ISSUER,
    "MAINSEQUENCE_CALLER_ASSERTION_JWKS_URL": ISSUER + "/fastapi/caller-keys/",
    "MAINSEQUENCE_ORGANIZATION_ENVIRONMENT_UID": ENVIRONMENT_UID,
}


@pytest.fixture(autouse=True)
def runtime_row_backend(monkeypatch: pytest.MonkeyPatch):
    """Every test starts and ends on ms-markets' runtime row backend.

    The connector's composition root selects the remote (Markets API) backend process-wide
    (ms-markets ADR 0047); a test that runs it must not leave the next test calling the Markets
    API. Tests that exercise the remote backend select it themselves.
    """

    from msm.api.remote import MSM_API_BACKEND_ENV, use_runtime_backend

    monkeypatch.delenv(MSM_API_BACKEND_ENV, raising=False)
    use_runtime_backend()
    yield
    use_runtime_backend()


@pytest.fixture
def clean_identity_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start from a local process: no deployment markers, no backend, no public routes."""

    for name in IDENTITY_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)


@dataclass
class LocalCaller:
    uid: str
    headers: dict[str, str]
    # Access token -> UID of the user the stand-in backend answers for it.
    users: dict[str, str] = field(default_factory=dict)
    backend_status: int = 200
    authorizations: list[str | None] = field(default_factory=list)

    def headers_for(self, uid: str) -> dict[str, str]:
        """Headers of another user of the same backend."""

        token = f"session-of-{uid}"
        self.users[token] = uid
        return {"Authorization": f"Bearer {token}"}


class _UsersMe(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        caller: LocalCaller = self.server.caller  # type: ignore[attr-defined]
        authorization = self.headers.get("Authorization")
        caller.authorizations.append(authorization)
        scheme, _, token = (authorization or "").partition(" ")
        if self.path != "/api/v1/users/me/":
            status, body = 404, {"detail": "Not found."}
        elif caller.backend_status != 200:
            status, body = caller.backend_status, {"detail": "Backend status for the test."}
        elif scheme != "Bearer" or token not in caller.users:
            status, body = 401, {"detail": "Given token not valid for any token type"}
        else:
            status, body = 200, {"uid": caller.users[token], "username": "operator"}
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args) -> None:
        pass


@pytest.fixture
def local_caller(monkeypatch: pytest.MonkeyPatch, clean_identity_environment: None):
    caller = LocalCaller(
        uid=CALLER_UID,
        headers={"Authorization": f"Bearer {LOCAL_TOKEN}"},
        users={LOCAL_TOKEN: CALLER_UID},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), _UsersMe)
    server.caller = caller  # type: ignore[attr-defined]
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    monkeypatch.setenv("MAINSEQUENCE_ENDPOINT", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    try:
        yield caller
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@dataclass
class HostedCaller:
    uid: str
    sign: Callable[..., str]
    forge: Callable[..., str]
    keys_available: bool = True

    def headers(self, **claims: object) -> dict[str, str]:
        return {ASSERTION_HEADER: self.sign(**claims)}

    def headers_for(self, uid: str) -> dict[str, str]:
        """Headers of another user calling through the platform."""

        return {ASSERTION_HEADER: self.sign(uid)}


def _assertion(
    key: ed25519.Ed25519PrivateKey,
    user: str,
    *,
    omit: tuple[str, ...] = (),
    **changes: object,
) -> str:
    now = int(time.time())
    claims: dict[str, object] = {
        "iss": ISSUER,
        "aud": f"urn:mainsequence:fapi:{RELEASE_UID}",
        "sub": user,
        "resource_release_uid": RELEASE_UID,
        "organization_environment_uid": ENVIRONMENT_UID,
        "iat": now,
        "nbf": now,
        "exp": now + 120,
        # Since mainsequence 9.0.18 every assertion carries the platform's fact about the
        # caller: whether it is an Organization admin. Since 9.0.32 it names no teams (membership
        # is checked on demand) and the verifier refuses any claim outside the exact set.
        "is_organization_admin": False,
    }
    claims.update(changes)
    for name in omit:
        claims.pop(name)
    return jwt.encode(
        claims,
        key,
        algorithm="EdDSA",
        headers={"kid": KEY_ID, "typ": ASSERTION_TYPE},
    )


@pytest.fixture
def hosted_caller(monkeypatch: pytest.MonkeyPatch, clean_identity_environment: None):
    for name, value in HOSTED_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    platform_key = ed25519.Ed25519PrivateKey.generate()
    forger_key = ed25519.Ed25519PrivateKey.generate()
    public = jwt.algorithms.OKPAlgorithm.to_jwk(platform_key.public_key(), as_dict=True)
    published = {
        "keys": [
            {
                "kid": KEY_ID,
                "alg": "EdDSA",
                "use": "sig",
                **{name: public[name] for name in ("kty", "crv", "x")},
            }
        ]
    }
    caller = HostedCaller(
        uid=CALLER_UID,
        sign=lambda user=CALLER_UID, **claims: _assertion(platform_key, user, **claims),
        forge=lambda user=CALLER_UID, **claims: _assertion(forger_key, user, **claims),
    )

    def discover_keys() -> dict[str, object]:
        if not caller.keys_available:
            raise ConnectionError("caller key discovery is unavailable")
        return published

    from_environment = CallerAssertionVerifier.from_environment.__func__
    monkeypatch.setattr(
        CallerAssertionVerifier,
        "from_environment",
        classmethod(lambda cls: from_environment(cls, fetch_jwks=discover_keys)),
    )
    return caller


@pytest.fixture(autouse=True)
def schema_is_current(monkeypatch: pytest.MonkeyPatch) -> None:
    """Launcher tests run as if the deployment's migration Job had finished (schema gate).

    The gate's readers are resolved when called, so replacing them here keeps every launcher test
    offline; `tests/test_schema_gate.py` passes its own readers where it tests the comparison.
    """

    from src.migrations import schema_gate

    monkeypatch.setattr(
        schema_gate,
        "applied_revisions",
        lambda migration: (
            schema_gate.code_head_revision(schema_gate.script_directory(migration)),
        ),
    )
    monkeypatch.setattr(schema_gate, "markets_api_version", schema_gate.required_markets_version)


@pytest.fixture
def registration_reads(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Serve the API's registration reads from two functions instead of Markets and MetaTables.

    ``install(account_row, detail_row)`` takes ``account_row(uid)`` (the Markets ``Account`` row,
    or ``None``) and ``detail_row(uid, family)`` (the stored detail row, or ``None``). The single
    and the batch reads both use them, so a route sees the same accounts whichever read it makes.
    """

    from api.app.services import accounts

    def install(account_row: Callable[..., object], detail_row: Callable[..., object]) -> None:
        def account_rows(uids):
            return {uid: row for uid in uids if (row := account_row(uid)) is not None}

        def detail_rows(family, uids):
            return {uid: row for uid in uids if (row := detail_row(uid, family)) is not None}

        monkeypatch.setattr(accounts, "_get_account_row", account_row)
        monkeypatch.setattr(accounts, "_get_account_rows", account_rows)
        monkeypatch.setattr(accounts, "_stored_detail_row", detail_row)
        monkeypatch.setattr(accounts, "_stored_detail_rows", detail_rows)

    return install
