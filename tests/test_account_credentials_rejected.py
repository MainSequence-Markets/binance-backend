"""A key Binance refuses is 400 ``binance_credentials_rejected``, never ``dependency_unavailable``.

Routes run through the SDK's real local request identity (``local_caller``); only Binance's answer
(``urllib.request.urlopen``) and the Markets reads below the services are replaced. A refusal must
never carry the key, the secret or Binance's own text, in a response or a log line.
"""

from __future__ import annotations

import io
import json
import logging
import socket
import urllib.error
import urllib.request
from collections.abc import Callable
from types import SimpleNamespace

import pytest
from api.app.main import create_app
from fastapi.testclient import TestClient

from src.account import services
from src.account.services import BinanceCredentials, BinanceCredentialsRejectedError

KEY = "hunchprobeNOTAKEY"
SECRET = "hunchprobeNOTASECRET"
BINANCE_TEXT = "Invalid API-key, IP, or permissions for action."
REJECTED_MESSAGE = "Binance rejected the API key."


Answer = Callable[[], BaseException]


def _binance_error(status: int, body: object | None = None) -> Answer:
    """A fresh ``HTTPError`` per request: its body is a stream that a read consumes."""

    payload = (
        b"" if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    )
    return lambda: urllib.error.HTTPError(
        "https://api.binance.com/api/v3/account", status, "refused", {}, io.BytesIO(payload)
    )


def _refusal(code: int, status: int = 400) -> Answer:
    return _binance_error(status, {"code": code, "msg": BINANCE_TEXT})


def _raises(error_type: type[BaseException], *args: object) -> Answer:
    return lambda: error_type(*args)


@pytest.fixture
def binance_answers(monkeypatch):
    """Make every signed Binance read raise ``answer()``; record what was sent and raised."""

    def install(answer: Answer) -> SimpleNamespace:
        calls = SimpleNamespace(sent=[], raised=[])

        def urlopen(request, *args, **kwargs):
            assert "binance" in request.full_url, request.full_url
            calls.sent.append(request)
            calls.raised.append(answer())
            raise calls.raised[-1]

        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        return calls

    return install


def _read(family: str = "spot"):
    return services.read_binance_account(
        account_family=family, credentials=BinanceCredentials(api_key=KEY, api_secret=SECRET)
    )


# --- The signed read ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        _binance_error(401),
        _refusal(-2015, status=401),
        _refusal(-2014),
        _refusal(-2015),
        _refusal(-1022),
        _refusal(-1002),
        _refusal(-2017),
        _refusal(-2015, status=403),
    ],
    ids=[
        "401-without-body",
        "401-invalid-key",
        "400-bad-key-format",
        "400-invalid-key-ip-or-permissions",
        "400-invalid-signature",
        "400-unauthorized",
        "400-keys-locked",
        "403-invalid-key",
    ],
)
@pytest.mark.parametrize("family", ["spot", "usdm_futures"])
def test_a_refused_key_raises_the_fixed_refusal(binance_answers, error, family) -> None:
    binance_answers(error)

    with pytest.raises(BinanceCredentialsRejectedError) as refused:
        _read(family)

    assert str(refused.value) == REJECTED_MESSAGE
    assert isinstance(refused.value, ValueError)
    # Nothing of Binance's answer travels with the refusal.
    assert refused.value.__cause__ is None and refused.value.__suppress_context__


@pytest.mark.parametrize(
    "error",
    [
        _binance_error(503),
        _binance_error(500, {"code": -1001, "msg": "Internal error"}),
        _refusal(-2015, status=502),
        _binance_error(403),
        _binance_error(403, b"<html>Request blocked</html>"),
        _binance_error(429, {"code": -1003, "msg": "Too many requests"}),
        _binance_error(418),
        _refusal(-1021),
        _binance_error(400, b"not json"),
        _binance_error(400, {"code": "-2015"}),
    ],
    ids=[
        "503",
        "500",
        "5xx-with-a-key-code",
        "403-waf",
        "403-html",
        "429-rate-limit",
        "418-ip-ban",
        "400-timestamp-outside-recv-window",
        "400-not-json",
        "400-code-not-an-integer",
    ],
)
def test_other_http_failures_are_unchanged(binance_answers, error) -> None:
    calls = binance_answers(error)

    with pytest.raises(urllib.error.HTTPError) as failed:
        _read()

    assert failed.value is calls.raised[-1]


@pytest.mark.parametrize(
    "error",
    [
        _raises(urllib.error.URLError, "connection refused"),
        _raises(socket.timeout, "timed out"),
        _raises(ConnectionResetError),
    ],
    ids=["url-error", "socket-timeout", "connection-reset"],
)
def test_network_failures_are_unchanged(binance_answers, error) -> None:
    calls = binance_answers(error)

    with pytest.raises(OSError) as failed:
        _read()

    assert failed.value is calls.raised[-1]


def test_the_request_still_carries_the_key_only_in_its_header(binance_answers) -> None:
    calls = binance_answers(_refusal(-2015, status=401))

    with pytest.raises(BinanceCredentialsRejectedError):
        _read()

    (request,) = calls.sent
    assert request.get_header("X-mbx-apikey") == KEY
    assert KEY not in request.full_url and SECRET not in request.full_url


# --- The API ------------------------------------------------------------------------------------


def _assert_rejected(response, caplog) -> None:
    assert response.status_code == 400, response.text
    assert response.json()["detail"] == {
        "code": "binance_credentials_rejected",
        "message": REJECTED_MESSAGE,
        "retryable": False,
    }
    _assert_nothing_leaked(response.text, caplog)


def _assert_nothing_leaked(text: str, caplog) -> None:
    logged = "\n".join(
        [record.getMessage() for record in caplog.records]
        + [repr(record.__dict__) for record in caplog.records]
    )
    for value in (KEY, SECRET, BINANCE_TEXT, "-2015"):
        assert value not in text
        assert value not in logged


def _account_row(uid: str, family: str = "spot") -> dict[str, object]:
    suffix = "__BINANCE" if family == "spot" else "__BINANCE_FUTURES"
    return {
        "uid": uid,
        "unique_identifier": f"fp{suffix}",
        "account_name": "Treasury",
        "is_paper": False,
        "account_is_active": True,
        "metadata_json": {"provider": "binance", "account_family": family},
    }


@pytest.mark.parametrize(
    "error",
    [_binance_error(401), _refusal(-2015, status=401), _refusal(-2015), _refusal(-1022)],
    ids=["401", "401-invalid-key", "400-invalid-key", "400-invalid-signature"],
)
@pytest.mark.parametrize("family", ["spot", "usdm_futures"])
def test_registering_a_refused_key_is_400(
    binance_answers, local_caller, caplog, error, family
) -> None:
    binance_answers(error)
    body = {"account_family": family, "api_key": KEY, "api_secret": SECRET}

    with caplog.at_level(logging.DEBUG), TestClient(create_app(attach_runtime=False)) as client:
        registered = client.post("/v1/accounts", json=body, headers=local_caller.headers)
        preflight = client.post(
            "/v1/accounts/registration/preflight", json=body, headers=local_caller.headers
        )

    _assert_rejected(registered, caplog)
    _assert_rejected(preflight, caplog)


@pytest.mark.parametrize(
    "error", [_binance_error(401), _refusal(-2015), _refusal(-2014)], ids=["401", "-2015", "-2014"]
)
def test_rotating_to_a_refused_key_is_400_and_stores_nothing(
    binance_answers, local_caller, caplog, monkeypatch, error
) -> None:
    from api.app.services import accounts

    stored: list[object] = []
    monkeypatch.setattr(accounts, "_get_account_row", lambda uid: _account_row(uid))
    monkeypatch.setattr(
        accounts, "store_account_credentials", lambda **kwargs: stored.append(kwargs)
    )
    binance_answers(error)

    with caplog.at_level(logging.DEBUG), TestClient(create_app(attach_runtime=False)) as client:
        response = client.patch(
            "/v1/accounts/account-1",
            json={"api_key": KEY, "api_secret": SECRET},
            headers=local_caller.headers,
        )

    _assert_rejected(response, caplog)
    assert stored == []


def test_syncing_with_a_stored_key_binance_now_refuses_is_a_failed_operation(
    binance_answers, local_caller, caplog, monkeypatch, registration_reads
) -> None:
    from api.app.services import accounts

    from src.account import build_account_unique_identifier

    # The stored key is this account's own: a sync checks that before it calls Binance.
    identifier = build_account_unique_identifier(account_family="usdm_futures", api_key=KEY)
    registration_reads(
        lambda uid: {**_account_row(uid, "usdm_futures"), "unique_identifier": identifier},
        lambda uid, family: {"api_key": "sealed", "api_secret": "sealed", "api_key_fingerprint": "fp"},
    )
    monkeypatch.setattr(accounts, "_context", lambda: "ctx")
    monkeypatch.setattr(
        services,
        "load_account_credentials",
        lambda **kwargs: BinanceCredentials(api_key=KEY, api_secret=SECRET),
    )
    binance_answers(_refusal(-2015, status=401))

    with caplog.at_level(logging.DEBUG), TestClient(create_app(attach_runtime=False)) as client:
        synced = client.post("/v1/accounts/account-1/actions/sync", headers=local_caller.headers)
        refreshed = client.post(
            "/v1/accounts/account-1/actions/refresh", headers=local_caller.headers
        )

    assert synced.status_code == 200, synced.text
    operation = synced.json()
    assert operation["status"] == "failed"
    assert operation["error"] == {
        "code": "binance_credentials_rejected",
        "message": REJECTED_MESSAGE,
        "retryable": False,
    }
    _assert_nothing_leaked(synced.text, caplog)
    _assert_rejected(refreshed, caplog)


@pytest.mark.parametrize(
    "error",
    [
        _binance_error(503),
        _binance_error(403),
        _refusal(-1021),
        _raises(urllib.error.URLError, "connection refused"),
        _raises(TimeoutError),
    ],
    ids=["503", "403-waf", "400-timestamp", "url-error", "timeout"],
)
def test_an_unreachable_or_failing_binance_is_still_dependency_unavailable(
    binance_answers, local_caller, caplog, error
) -> None:
    binance_answers(error)
    body = {"account_family": "spot", "api_key": KEY, "api_secret": SECRET}

    with caplog.at_level(logging.DEBUG), TestClient(create_app(attach_runtime=False)) as client:
        response = client.post("/v1/accounts", json=body, headers=local_caller.headers)

    assert response.status_code == 503, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "dependency_unavailable"
    assert detail["retryable"] is True
    _assert_nothing_leaked(response.text, caplog)
