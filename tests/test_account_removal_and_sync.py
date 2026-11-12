"""Removing an account deletes its stored keys (#11); the account sync operation (#12).

Routes run through the SDK's real local request identity (``local_caller``); only the Markets and
Binance reads below the services are replaced.
"""

from __future__ import annotations

import datetime as dt

import pytest
from api.app.main import create_app
from fastapi.testclient import TestClient

KEY = "AKIAEXAMPLEKEY"
SECRET = "hunter2-secret"
WHEN = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.timezone.utc)


def _account_row(uid: str, family: str) -> dict[str, object]:
    suffix = "__BINANCE" if family == "spot" else "__BINANCE_FUTURES"
    return {
        "uid": uid,
        "unique_identifier": f"fp{suffix}",
        "account_name": "Treasury",
        "is_paper": False,
        "account_is_active": True,
        "metadata_json": {"provider": "binance", "account_family": family},
    }


# --- #11: removal deletes the stored keys -------------------------------------------------------


def test_delete_credentials_nulls_both_columns_through_the_model(monkeypatch) -> None:
    from msm.repositories import crud

    from src.account import services
    from src.account.binance_account_details import BinanceSpotAccountDetails

    captured: dict[str, object] = {}

    def fake_update_model(context, *, model, uid, values, returning):
        captured.update(context=context, model=model, uid=uid, values=values, returning=returning)
        return {"rows": []}

    monkeypatch.setattr(crud, "update_model", fake_update_model)
    services.delete_account_credentials(
        account_uid="account-1", account_family="spot", acting_user_uid="person-1", context="ctx"
    )

    assert captured["model"] is BinanceSpotAccountDetails
    assert (captured["uid"], captured["context"], captured["returning"]) == ("account-1", "ctx", False)
    values = captured["values"]
    assert values["api_key"] is None and values["api_secret"] is None
    assert values["credentials_updated_by_user_uid"] == "person-1"
    # The fingerprint is the account identity, not a key value: it stays so the same key
    # registered again names the same Account.
    assert "api_key_fingerprint" not in values


def test_a_null_credential_is_bound_as_null_not_as_an_envelope() -> None:
    from src.account.binance_account_details import BinanceFuturesAccountDetail

    for column in ("api_key", "api_secret"):
        column_type = BinanceFuturesAccountDetail.__table__.c[column].type
        assert column_type.process_bind_param(None, dialect=None) is None


@pytest.mark.parametrize("family", ["spot", "usdm_futures"])
def test_removal_deletes_the_keys_then_deactivates(monkeypatch, local_caller, family) -> None:
    from api.app.services import accounts

    calls: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(accounts, "_get_account_row", lambda uid: _account_row(uid, family))
    monkeypatch.setattr(accounts, "_context", lambda: "ctx")
    monkeypatch.setattr(
        accounts, "delete_account_credentials", lambda **kwargs: calls.append(("delete", kwargs))
    )
    monkeypatch.setattr(
        accounts, "_update_account", lambda uid, **changes: calls.append(("update", changes)) or {}
    )

    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.delete("/v1/accounts/account-1", headers=local_caller.headers)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "account_uid": "account-1",
        "removed": True,
        "credentials_deleted": True,
        "account_deactivated": True,
        "holdings_retained": True,
    }
    assert [name for name, _ in calls] == ["delete", "update"]
    assert calls[0][1] == {
        "account_uid": "account-1",
        "account_family": family,
        "acting_user_uid": local_caller.uid,
        "context": "ctx",
    }
    assert calls[1][1] == {"account_is_active": False}


def test_bulk_removal_says_the_keys_are_deleted(monkeypatch, local_caller) -> None:
    from api.app.routers import accounts as router
    from api.app.services import accounts

    monkeypatch.setattr(router, "get_account", lambda uid: object())
    monkeypatch.setattr(accounts, "_get_account_row", lambda uid: _account_row(uid, "spot"))
    monkeypatch.setattr(accounts, "_context", lambda: "ctx")
    deleted: list[str] = []
    monkeypatch.setattr(
        accounts, "delete_account_credentials", lambda **kwargs: deleted.append(kwargs["account_uid"])
    )
    monkeypatch.setattr(accounts, "_update_account", lambda uid, **changes: {})
    body = {"selection": {"mode": "explicit", "uids": ["a-1", "a-2"]}, "options": {}}

    with TestClient(create_app(attach_runtime=False)) as client:
        preflight = client.post(
            "/v1/accounts/actions/remove/preflight", json=body, headers=local_caller.headers
        )
        removed = client.post("/v1/accounts/actions/remove", json=body, headers=local_caller.headers)

    assert preflight.status_code == 200, preflight.text
    assert "keys" in preflight.json()["detail"]
    assert removed.status_code == 200, removed.text
    assert [item["credentials_deleted"] for item in removed.json()["results"]] == [True, True]
    assert deleted == ["a-1", "a-2"]


# --- #12: the account sync operation ------------------------------------------------------------


def _stub_sync(monkeypatch, *, family: str, has_keys: bool = True, capture=None) -> None:
    from api.app.services import accounts

    monkeypatch.setattr(accounts, "_get_account_row", lambda uid: _account_row(uid, family))
    monkeypatch.setattr(
        accounts,
        "_stored_detail_row",
        lambda uid, fam: {"api_key": has_keys, "api_secret": has_keys, "api_key_fingerprint": "fp"},
    )
    monkeypatch.setattr(
        accounts,
        "capture_holdings",
        capture
        or (
            lambda uid, **kwargs: {
                "account_uid": uid,
                "holdings_set_uid": f"set-{uid}",
                "time_index": WHEN,
                "holdings_rows": 3,
                "unresolved_symbols": ["XYZ"],
            }
        ),
    )


@pytest.mark.parametrize("family", ["spot", "usdm_futures"])
def test_sync_answers_a_succeeded_operation_and_serves_it_back(
    monkeypatch, local_caller, family
) -> None:
    _stub_sync(monkeypatch, family=family)

    with TestClient(create_app(attach_runtime=False)) as client:
        synced = client.post("/v1/accounts/account-1/actions/sync", headers=local_caller.headers)
        operation_uid = synced.json()["operation_uid"]
        polled = client.get(f"/v1/operations/{operation_uid}", headers=local_caller.headers)

    assert synced.status_code == 200, synced.text
    operation = synced.json()
    assert operation["action"] == "account_sync"
    assert operation["status"] == "succeeded"
    assert operation["error"] is None
    assert operation["request"] == {"account_uid": "account-1"}
    assert operation["result"] == {
        "account_uid": "account-1",
        "holdings_set_uid": "set-account-1",
        "time_index": "2026-11-09T12:00:00Z",
        "holdings_rows": 3,
        "extra": {"unresolved_symbols": ["XYZ"]},
    }
    assert synced.headers["cache-control"] == "no-store"
    assert polled.status_code == 200, polled.text
    assert polled.json() == operation


def test_sync_refuses_an_unknown_account(monkeypatch, local_caller) -> None:
    from api.app.services import accounts

    monkeypatch.setattr(accounts, "_get_account_row", lambda uid: None)
    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.post("/v1/accounts/missing/actions/sync", headers=local_caller.headers)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"


def test_sync_refuses_an_account_without_keys_such_as_a_removed_one(monkeypatch, local_caller) -> None:
    captured: list[str] = []
    _stub_sync(
        monkeypatch,
        family="spot",
        has_keys=False,
        capture=lambda uid, **kwargs: captured.append(uid),
    )

    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.post("/v1/accounts/account-1/actions/sync", headers=local_caller.headers)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "account_credentials_missing"
    assert captured == []


def test_a_failed_capture_is_a_failed_operation_without_any_key(monkeypatch, local_caller) -> None:
    from src.account.services import CredentialsUnavailableError

    def capture(uid, **kwargs):
        raise CredentialsUnavailableError(f"Cannot decrypt api_key {KEY} {SECRET}: BINANCE_CONNECTORS_DATA_KEY")

    _stub_sync(monkeypatch, family="usdm_futures", capture=capture)
    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.post("/v1/accounts/account-1/actions/sync", headers=local_caller.headers)

    assert response.status_code == 200, response.text
    operation = response.json()
    assert operation["status"] == "failed"
    assert operation["result"] is None
    assert operation["error"]["code"] == "dependency_unavailable"
    assert operation["error"]["retryable"] is True
    for value in (KEY, SECRET, "BINANCE_CONNECTORS_DATA_KEY"):
        assert value not in response.text


def test_an_operation_is_served_only_to_its_owner(monkeypatch, local_caller) -> None:
    from api.app.services import account_sync

    _stub_sync(monkeypatch, family="spot")
    operation = account_sync.sync_account("account-1", owner_uid="someone-else")

    with pytest.raises(LookupError):
        account_sync.get_sync_operation(operation.operation_uid, owner_uid="another-caller")
    with TestClient(create_app(attach_runtime=False)) as client:
        foreign = client.get(f"/v1/operations/{operation.operation_uid}", headers=local_caller.headers)
        unknown = client.get(
            "/v1/operations/00000000-0000-0000-0000-000000000000", headers=local_caller.headers
        )

    assert foreign.status_code == 404
    assert unknown.status_code == 404


def test_the_capture_route_stays_until_hunch_moves_to_the_sync(monkeypatch, local_caller) -> None:
    from api.app.routers import holdings as router

    monkeypatch.setattr(
        router,
        "capture_holdings",
        lambda uid, **kwargs: {
            "account_uid": uid,
            "holdings_set_uid": "set-1",
            "time_index": WHEN,
            "holdings_rows": 1,
            "unresolved_symbols": [],
        },
    )
    with TestClient(create_app(attach_runtime=False)) as client:
        response = client.post(
            "/v1/accounts/account-1/holdings/actions/capture", headers=local_caller.headers
        )

    assert response.status_code == 200, response.text
    assert response.json()["holdings_set_uid"] == "set-1"
