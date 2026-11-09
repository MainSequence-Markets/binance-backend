"""Account owners vouched for by trusted applications (ADR 0022, after alpaca-connectors ADR 0019).

The API is called through the SDK's real local request identity (``local_caller``), which attaches
the request's ``baggage`` header to the OpenTelemetry context once it has verified the caller.
``CALLER_UID`` is the vouching caller on the allow-list; ``OTHER_CALLER_UID`` is not.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from api.app.caller_context import (
    VOUCHING_CALLERS_ENV,
    VouchingCallersConfigurationError,
    parse_vouching_callers,
)
from api.app.identity import acting_owner
from api.app.main import create_app
from api.app.schemas import AccountResponse
from conftest import CALLER_UID
from fastapi.testclient import TestClient

from src.account.ownership import (
    AccountOwnedByAnotherError,
    AccountOwner,
    registered_owner,
    require_owner_may_register,
)

ROOT = Path(__file__).resolve().parents[1]
OTHER_CALLER_UID = "66666666-6666-4666-8666-666666666666"
GATEWAY_UID = "77777777-7777-4777-8777-777777777777"
UNTRUSTED_GATEWAY_UID = "88888888-8888-4888-8888-888888888888"
PERSON_ID = "person-0001"
OTHER_PERSON_ID = "person-0002"
SEGMENT = "acme"
GATEWAY_KEY = f"mainsequence.{SEGMENT}.external_user_gateway"
USER_KEY = f"mainsequence.{SEGMENT}.external_user_uid"
PERSON = AccountOwner(gateway_uid=GATEWAY_UID, user_uid=PERSON_ID)
OTHER_PERSON = AccountOwner(gateway_uid=GATEWAY_UID, user_uid=OTHER_PERSON_ID)
ALLOW_LIST = json.dumps(
    [{"caller_uid": CALLER_UID, "segment": SEGMENT, "gateway_uids": [GATEWAY_UID]}]
)


def baggage(gateway: str | None = GATEWAY_UID, person: str | None = PERSON_ID) -> dict[str, str]:
    members = [
        f"{key}={value}" for key, value in ((GATEWAY_KEY, gateway), (USER_KEY, person)) if value
    ]
    return {"baggage": ",".join(members)} if members else {}


def account_row(uid: str = "account-1", family: str = "spot") -> dict[str, Any]:
    suffix = "__BINANCE" if family == "spot" else "__BINANCE_FUTURES"
    return {
        "uid": uid,
        "unique_identifier": f"fp{suffix}",
        "account_name": "Treasury",
        "is_paper": False,
        "account_is_active": True,
        "metadata_json": {"provider": "binance", "account_family": family},
    }


def detail_row(owner: AccountOwner | None) -> dict[str, Any]:
    return {
        "api_key": True,
        "api_secret": True,
        "api_key_fingerprint": "fp",
        **(owner.column_values() if owner else {}),
    }


@pytest.fixture
def vouching(monkeypatch: pytest.MonkeyPatch, local_caller) -> SimpleNamespace:
    """The local caller is on the allow-list for one gateway; the other local caller is not."""

    monkeypatch.setenv(VOUCHING_CALLERS_ENV, ALLOW_LIST)
    app = create_app(attach_runtime=False)

    @app.get("/test/acting-owner")
    def probe() -> dict[str, str]:
        owner = acting_owner()
        return {"gateway_uid": owner.gateway_uid, "user_uid": owner.user_uid}

    other_headers = local_caller.headers_for(OTHER_CALLER_UID)
    return SimpleNamespace(
        client=TestClient(app),
        headers=lambda **extra: {**local_caller.headers, **extra},
        other_headers=lambda **extra: {**other_headers, **extra},
    )


# --- The owner pair -----------------------------------------------------------------------------


def test_a_main_sequence_user_is_never_an_external_person() -> None:
    assert not AccountOwner.main_sequence_user(CALLER_UID).is_external
    assert PERSON.is_external
    assert PERSON.column_values() == {"owner_gateway_uid": GATEWAY_UID, "owner_user_uid": PERSON_ID}


def test_registered_owner_reads_both_columns_or_none() -> None:
    assert registered_owner(detail_row(PERSON)) == PERSON
    assert registered_owner(detail_row(None)) is None
    assert registered_owner({"owner_gateway_uid": GATEWAY_UID, "owner_user_uid": None}) is None
    assert registered_owner(None) is None


@pytest.mark.parametrize(
    "existing", [None, detail_row(None), detail_row(PERSON)], ids=["new", "unowned", "same"]
)
def test_a_new_unowned_or_same_owner_registration_proceeds(existing) -> None:
    require_owner_may_register(existing, PERSON)


def test_another_owners_account_is_refused_without_naming_the_owner() -> None:
    with pytest.raises(AccountOwnedByAnotherError) as refused:
        require_owner_may_register(detail_row(PERSON), AccountOwner.main_sequence_user("u-1"))
    assert GATEWAY_UID not in str(refused.value)
    assert PERSON_ID not in str(refused.value)


def test_a_rotation_never_writes_the_owner() -> None:
    from src.account.services import BinanceCredentials, credential_column_values

    values = credential_column_values(
        BinanceCredentials(api_key="KEY", api_secret="SECRET"), acting_user_uid=CALLER_UID
    )
    assert "owner_gateway_uid" not in values and "owner_user_uid" not in values


def test_removal_clears_the_owner_with_the_keys(monkeypatch) -> None:
    from msm.repositories import crud

    from src.account import services

    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        crud, "update_model", lambda context, **kwargs: captured.update(kwargs) or {"rows": []}
    )
    services.delete_account_credentials(
        account_uid="account-1", account_family="usdm_futures", acting_user_uid=CALLER_UID, context="c"
    )
    values = captured["values"]
    assert values["owner_gateway_uid"] is None and values["owner_user_uid"] is None


# --- The allow-list -----------------------------------------------------------------------------


@pytest.mark.parametrize("raw", [None, "", "  ", "[]"])
def test_an_unset_or_empty_allow_list_trusts_no_caller(raw) -> None:
    assert parse_vouching_callers(raw) == {}


def test_a_valid_allow_list_is_keyed_by_caller() -> None:
    callers = parse_vouching_callers(ALLOW_LIST)
    entry = callers[CALLER_UID]
    assert entry.gateway_uids == frozenset({GATEWAY_UID})
    assert (entry.gateway_key, entry.user_key) == (GATEWAY_KEY, USER_KEY)


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "{}",
        '[{"caller_uid": "c"}]',
        '[{"caller_uid": "", "segment": "acme", "gateway_uids": ["g"]}]',
        '[{"caller_uid": "c", "segment": "Bad Segment", "gateway_uids": ["g"]}]',
        '[{"caller_uid": "c", "segment": "acme", "gateway_uids": []}]',
        '[{"caller_uid": "c", "segment": "acme", "gateway_uids": ["g"], "extra": 1}]',
        '[{"caller_uid": "c", "segment": "acme", "gateway_uids": ["g"]},'
        ' {"caller_uid": "c", "segment": "b", "gateway_uids": ["g"]}]',
    ],
)
def test_a_malformed_allow_list_is_refused_without_quoting_it(raw) -> None:
    with pytest.raises(VouchingCallersConfigurationError) as refused:
        parse_vouching_callers(raw)
    assert "Bad Segment" not in str(refused.value)


def test_a_malformed_allow_list_fails_application_creation(monkeypatch) -> None:
    monkeypatch.setenv(VOUCHING_CALLERS_ENV, "not json")
    with pytest.raises(VouchingCallersConfigurationError):
        create_app(attach_runtime=False)


def test_the_workflow_lists_no_vouching_caller_yet() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".mainsequence/workflows/binance-connectors-api.yaml").read_text()
    )
    api = next(r for r in workflow["resources"] if r["key"] == "binance-connectors-api")
    env = {item["name"]: item["value"] for item in api["spec"].get("env_vars", [])}
    assert env[VOUCHING_CALLERS_ENV] == "[]"
    assert parse_vouching_callers(env[VOUCHING_CALLERS_ENV]) == {}


# --- The acting owner ---------------------------------------------------------------------------


def _probe(client: TestClient, headers: dict[str, str]):
    return client.get("/test/acting-owner", headers=headers)


def test_a_listed_caller_acts_for_the_person_it_names(vouching) -> None:
    response = _probe(vouching.client, vouching.headers(**baggage()))
    assert response.status_code == 200, response.text
    assert response.json() == {"gateway_uid": GATEWAY_UID, "user_uid": PERSON_ID}


def test_a_listed_caller_without_context_acts_for_itself(vouching) -> None:
    response = _probe(vouching.client, vouching.headers())
    assert response.json() == {"gateway_uid": CALLER_UID, "user_uid": CALLER_UID}


def test_an_untrusted_gateway_is_refused(vouching) -> None:
    response = _probe(vouching.client, vouching.headers(**baggage(gateway=UNTRUSTED_GATEWAY_UID)))
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "caller_context_untrusted_gateway"
    assert UNTRUSTED_GATEWAY_UID not in response.text and PERSON_ID not in response.text


@pytest.mark.parametrize(
    "context",
    [
        baggage(person=None),
        baggage(gateway=None),
        baggage(person=GATEWAY_UID),
        baggage(person="p" * 256),
    ],
    ids=["gateway-only", "person-only", "equal-values", "oversized"],
)
def test_an_incomplete_or_invalid_pair_is_refused(vouching, context) -> None:
    response = _probe(vouching.client, vouching.headers(**context))
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "caller_context_invalid"
    assert PERSON_ID not in response.text


def test_context_from_a_caller_outside_the_allow_list_is_never_used(vouching) -> None:
    response = _probe(vouching.client, vouching.other_headers(**baggage()))
    assert response.status_code == 200, response.text
    assert response.json() == {"gateway_uid": OTHER_CALLER_UID, "user_uid": OTHER_CALLER_UID}


def test_a_requester_bound_call_acts_for_its_requester(vouching, monkeypatch) -> None:
    from api.app import identity

    monkeypatch.setattr(identity, "requester_uid", lambda: "requester-1")
    response = _probe(vouching.client, vouching.headers(**baggage()))
    assert response.json() == {"gateway_uid": "requester-1", "user_uid": "requester-1"}


# --- Registration -------------------------------------------------------------------------------


def _stub_registration(monkeypatch, *, existing: dict[str, Any] | None) -> dict[str, Any]:
    from msm.api.accounts import Account
    from msm.repositories import crud

    import src.assets.msm_runtime as msm_runtime
    from src.account import services

    calls: dict[str, Any] = {"writes": []}
    snapshot = services.BinanceAccountSnapshot(
        account_family="spot", api_key_fingerprint="fp", balances=[], raw_payload={}
    )
    monkeypatch.setattr(services, "read_binance_account", lambda **kwargs: snapshot)
    monkeypatch.setattr(
        msm_runtime,
        "create_spot_markets_runtime",
        lambda **kwargs: SimpleNamespace(context="runtime-context"),
    )
    monkeypatch.setattr(services, "_existing_detail_row", lambda context, model, identifier: existing)

    def account_upsert(**kwargs):
        calls["writes"].append("account")
        return SimpleNamespace(uid="account-1")

    def upsert_model(context, *, model, values, conflict_columns):
        calls["writes"].append("detail")
        calls["detail_values"] = values
        return {"rows": []}

    monkeypatch.setattr(Account, "upsert", staticmethod(account_upsert))
    monkeypatch.setattr(crud, "upsert_model", upsert_model)

    def ensure_assets(identifiers):
        calls["writes"].append("assets")
        return set()

    monkeypatch.setattr(services, "_ensure_currency_assets_registered", ensure_assets)
    monkeypatch.setattr(
        services,
        "publish_account_holdings",
        lambda **kwargs: calls["writes"].append("holdings") or "set-1",
    )
    return calls


def _register(owner: AccountOwner | None):
    from src.account import services

    return services.register_binance_account(
        account_family="spot",
        credentials=services.BinanceCredentials(api_key="KEY", api_secret="SECRET"),
        acting_user_uid=CALLER_UID,
        owner=owner,
    )


def test_another_owners_account_is_refused_before_any_write(monkeypatch) -> None:
    calls = _stub_registration(monkeypatch, existing=detail_row(OTHER_PERSON))
    with pytest.raises(AccountOwnedByAnotherError):
        _register(PERSON)
    assert calls["writes"] == []


@pytest.mark.parametrize(
    "existing", [None, detail_row(None), detail_row(PERSON)], ids=["new", "unowned", "same"]
)
def test_a_registration_records_the_owner_and_keeps_the_caller_as_author(
    monkeypatch, existing
) -> None:
    calls = _stub_registration(monkeypatch, existing=existing)
    _register(PERSON)
    values = calls["detail_values"]
    assert (values["owner_gateway_uid"], values["owner_user_uid"]) == (GATEWAY_UID, PERSON_ID)
    # The vouching caller stays the key author; the person has no Main Sequence user.
    assert values["credentials_updated_by_user_uid"] == CALLER_UID


def test_a_registration_without_an_owner_leaves_it_alone(monkeypatch) -> None:
    calls = _stub_registration(monkeypatch, existing=detail_row(OTHER_PERSON))
    _register(None)
    assert "owner_gateway_uid" not in calls["detail_values"]


# --- The API ------------------------------------------------------------------------------------


def _response(owner: AccountOwner | None) -> AccountResponse:
    return AccountResponse(
        uid="account-1",
        account_uid="account-1",
        unique_identifier="fp__BINANCE",
        account_name="Treasury",
        account_family="spot",
        is_paper=False,
        account_is_active=True,
        has_credentials=True,
        owner=(
            {"gateway_uid": owner.gateway_uid, "user_uid": owner.user_uid} if owner else None
        ),
    )


@pytest.mark.parametrize(
    ("context", "expected"),
    [(baggage(), PERSON), ({}, AccountOwner.main_sequence_user(CALLER_UID))],
    ids=["vouched", "main-sequence-user"],
)
def test_registration_records_the_acting_owner(vouching, monkeypatch, context, expected) -> None:
    from api.app.services import accounts

    captured: dict[str, Any] = {}

    def register(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(account_uid="account-1")

    monkeypatch.setattr(accounts, "register_binance_account", register)
    monkeypatch.setattr(accounts, "get_account", lambda uid: _response(captured["owner"]))
    response = vouching.client.post(
        "/v1/accounts",
        json={"account_name": "Treasury", "api_key": "KEY", "api_secret": "SECRET"},
        headers=vouching.headers(**context),
    )

    assert response.status_code == 201, response.text
    assert captured["owner"] == expected
    assert captured["acting_user_uid"] == CALLER_UID
    assert response.json()["owner"] == {
        "gateway_uid": expected.gateway_uid,
        "user_uid": expected.user_uid,
    }
    assert "SECRET" not in response.text


def test_registering_another_owners_account_is_409(vouching, monkeypatch) -> None:
    from api.app.services import accounts

    def register(**kwargs):
        raise AccountOwnedByAnotherError()

    monkeypatch.setattr(accounts, "register_binance_account", register)
    response = vouching.client.post(
        "/v1/accounts",
        json={"api_key": "KEY", "api_secret": "SECRET"},
        headers=vouching.headers(**baggage()),
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "account_owned_by_another"
    assert GATEWAY_UID not in response.text


def test_registration_preflight_reports_another_owners_account(vouching, monkeypatch) -> None:
    from api.app.services import accounts

    monkeypatch.setattr(
        accounts,
        "plan_binance_account",
        lambda **kwargs: {
            "allowed": True,
            "detail": "ok",
            "account_family": "spot",
            "account_unique_identifier": "fp__BINANCE",
            "blockers": [],
            "warnings": [],
        },
    )
    monkeypatch.setattr(
        accounts, "_registration_by_identifier", lambda identifier, family: detail_row(OTHER_PERSON)
    )
    response = vouching.client.post(
        "/v1/accounts/registration/preflight",
        json={"api_key": "KEY", "api_secret": "SECRET"},
        headers=vouching.headers(**baggage()),
    )
    assert response.status_code == 200, response.text
    assert response.json()["allowed"] is False
    assert OTHER_PERSON_ID not in response.text


def _capture_listing(monkeypatch) -> dict[str, Any]:
    from api.app.routers import accounts as router
    from api.app.services.common import collection_response

    captured: dict[str, Any] = {}

    def list_accounts(**kwargs):
        captured.update(kwargs)
        return collection_response(items=[], total=0, limit=kwargs["limit"], offset=kwargs["offset"])

    monkeypatch.setattr(router, "list_accounts", list_accounts)
    return captured


def test_a_vouched_listing_is_scoped_to_the_person(vouching, monkeypatch) -> None:
    captured = _capture_listing(monkeypatch)
    response = vouching.client.get("/v1/accounts", headers=vouching.headers(**baggage()))
    assert response.status_code == 200, response.text
    assert captured["owner"] == PERSON


def test_a_vouched_filter_for_someone_else_lists_nothing(vouching, monkeypatch) -> None:
    captured = _capture_listing(monkeypatch)
    response = vouching.client.get(
        "/v1/accounts",
        params={"owner_gateway_uid": GATEWAY_UID, "owner_user_uid": OTHER_PERSON_ID},
        headers=vouching.headers(**baggage()),
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"] == []
    assert captured == {}


def test_a_main_sequence_caller_lists_everything_or_filters_by_owner(vouching, monkeypatch) -> None:
    captured = _capture_listing(monkeypatch)
    vouching.client.get("/v1/accounts", headers=vouching.headers())
    assert captured["owner"] is None
    vouching.client.get(
        "/v1/accounts",
        params={"owner_gateway_uid": GATEWAY_UID, "owner_user_uid": PERSON_ID},
        headers=vouching.headers(),
    )
    assert captured["owner"] == PERSON
    half = vouching.client.get(
        "/v1/accounts", params={"owner_gateway_uid": GATEWAY_UID}, headers=vouching.headers()
    )
    assert half.status_code == 400


def test_the_owner_filter_reaches_the_detail_table_query(monkeypatch) -> None:
    from api.app.services import accounts
    from msm.repositories import base

    statements: list[str] = []

    def compile_statement(statement, *, context, operation):
        statements.append(str(statement))
        return statement

    monkeypatch.setattr(accounts, "_context", lambda: "ctx")
    monkeypatch.setattr(base, "compile_markets_statement", compile_statement)
    monkeypatch.setattr(base, "execute_markets_operation", lambda operation, *, context: {"rows": []})
    monkeypatch.setattr(accounts, "operation_result_rows", lambda result: [])
    accounts._registered_account_uids(owner=PERSON)
    assert len(statements) == 2
    assert all("owner_gateway_uid" in sql and "owner_user_uid" in sql for sql in statements)


ACCOUNT_ROUTES = [
    ("GET", "/v1/accounts/account-1", None),
    ("PATCH", "/v1/accounts/account-1", {"account_name": "Renamed"}),
    ("DELETE", "/v1/accounts/account-1", None),
    ("POST", "/v1/accounts/account-1/actions/refresh", None),
    ("POST", "/v1/accounts/account-1/actions/sync", None),
    ("GET", "/v1/accounts/account-1/holdings", None),
    ("GET", "/v1/accounts/account-1/holdings/latest", None),
    ("POST", "/v1/accounts/account-1/holdings/actions/capture/preflight", None),
    ("POST", "/v1/accounts/account-1/holdings/actions/capture", None),
    ("GET", "/v1/accounts/account-1/holdings/set-1", None),
    (
        "POST",
        "/v1/accounts/actions/remove/preflight",
        {"selection": {"mode": "explicit", "uids": ["account-1"]}, "options": {}},
    ),
    (
        "POST",
        "/v1/accounts/actions/remove",
        {"selection": {"mode": "explicit", "uids": ["account-1"]}, "options": {}},
    ),
    (
        "POST",
        "/v1/accounts/actions/capture-holdings/preflight",
        {"selection": {"mode": "explicit", "uids": ["account-1"]}, "options": {}},
    ),
    (
        "POST",
        "/v1/accounts/actions/capture-holdings",
        {"selection": {"mode": "explicit", "uids": ["account-1"]}, "options": {}},
    ),
]


def _forbid_services(monkeypatch) -> list[str]:
    """Every service an account route reaches records that it was called."""

    from api.app.routers import accounts as accounts_router
    from api.app.routers import holdings as holdings_router
    from api.app.services import account_sync

    called: list[str] = []

    def recorder(name):
        def call(*args, **kwargs):
            called.append(name)
            raise AssertionError(f"{name} must not run for another person's account")

        return call

    for module, names in (
        (
            accounts_router,
            (
                "get_account",
                "update_account_registration",
                "remove_account_registration",
                "refresh_account_registration",
                "capture_holdings",
                "preflight_holdings",
            ),
        ),
        (
            holdings_router,
            ("list_holdings", "capture_holdings", "preflight_holdings", "get_holdings_snapshot"),
        ),
        (account_sync, ("sync_account",)),
    ):
        for name in names:
            monkeypatch.setattr(module, name, recorder(name))
    from api.app.routers import accounts as router

    monkeypatch.setattr(router, "sync_account", recorder("sync_account"))
    return called


@pytest.mark.parametrize(("method", "path", "body"), ACCOUNT_ROUTES)
def test_a_vouched_call_never_reaches_another_persons_account(
    vouching, monkeypatch, method, path, body
) -> None:
    from api.app.services import accounts

    monkeypatch.setattr(accounts, "_get_account_row", lambda uid: account_row(uid))
    monkeypatch.setattr(accounts, "_detail_row", lambda uid, family: detail_row(OTHER_PERSON))
    called = _forbid_services(monkeypatch)

    response = vouching.client.request(
        method, path, json=body, headers=vouching.headers(**baggage())
    )

    assert response.status_code == 404, response.text
    assert response.json()["detail"]["code"] == "not_found"
    assert called == []
    assert OTHER_PERSON_ID not in response.text


def test_a_vouched_call_reaches_the_persons_own_account(vouching, monkeypatch) -> None:
    from api.app.routers import accounts as router
    from api.app.services import accounts

    monkeypatch.setattr(accounts, "_get_account_row", lambda uid: account_row(uid))
    monkeypatch.setattr(accounts, "_detail_row", lambda uid, family: detail_row(PERSON))
    monkeypatch.setattr(router, "get_account", lambda uid: _response(PERSON))

    response = vouching.client.get("/v1/accounts/account-1", headers=vouching.headers(**baggage()))
    assert response.status_code == 200, response.text
    assert response.json()["owner"] == {"gateway_uid": GATEWAY_UID, "user_uid": PERSON_ID}


def test_a_main_sequence_callers_call_reads_no_owner(vouching, monkeypatch) -> None:
    from api.app.routers import accounts as router
    from api.app.services import accounts

    def no_read(*args, **kwargs):
        raise AssertionError("A Main Sequence caller's call reads no owner.")

    monkeypatch.setattr(accounts, "_get_account_row", no_read)
    monkeypatch.setattr(router, "get_account", lambda uid: _response(OTHER_PERSON))
    response = vouching.client.get("/v1/accounts/account-1", headers=vouching.headers())
    assert response.status_code == 200, response.text


def test_a_sync_operation_belongs_to_the_person_not_the_vouching_caller(
    vouching, monkeypatch
) -> None:
    from api.app.services import accounts

    monkeypatch.setattr(accounts, "_get_account_row", lambda uid: account_row(uid))
    monkeypatch.setattr(accounts, "_detail_row", lambda uid, family: detail_row(PERSON))
    monkeypatch.setattr(
        accounts,
        "capture_holdings",
        lambda uid: {
            "account_uid": uid,
            "holdings_set_uid": "set-1",
            "time_index": "2026-11-09T12:00:00Z",
            "holdings_rows": 0,
            "unresolved_symbols": [],
        },
    )
    synced = vouching.client.post(
        "/v1/accounts/account-1/actions/sync", headers=vouching.headers(**baggage())
    )
    assert synced.status_code == 200, synced.text
    path = f"/v1/operations/{synced.json()['operation_uid']}"

    own = vouching.client.get(path, headers=vouching.headers(**baggage()))
    other_person = vouching.client.get(
        path, headers=vouching.headers(**baggage(person=OTHER_PERSON_ID))
    )
    caller_itself = vouching.client.get(path, headers=vouching.headers())

    assert own.status_code == 200, own.text
    assert other_person.status_code == 404
    assert caller_itself.status_code == 404


# --- Revision 0022 ------------------------------------------------------------------------------


def _revision():
    path = ROOT / "src/migrations/versions/binance_connectors/0022_adr_0022_account_owner.py"
    spec = importlib.util.spec_from_file_location("revision_0022", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_revision_0022_adds_the_owner_pair_to_both_detail_tables() -> None:
    from src.account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )

    revision = _revision()
    assert (revision.revision, revision.down_revision) == ("0022", "0021")
    for model in (BinanceSpotAccountDetails, BinanceFuturesAccountDetail):
        table = model.__table__
        assert table.c["owner_gateway_uid"].type.length == 64
        assert table.c["owner_user_uid"].type.length == 255
        assert table.c["owner_gateway_uid"].nullable and table.c["owner_user_uid"].nullable
        (index,) = [
            index
            for index in table.indexes
            if [column.name for column in index.columns] == ["owner_gateway_uid", "owner_user_uid"]
        ]
        assert revision.OWNER_INDEXES[table.name] == index.name


def test_revision_0022_backfills_only_rows_that_still_hold_keys() -> None:
    import inspect

    source = inspect.getsource(_revision().upgrade)
    assert "credentials_updated_by_user_uid IS NOT NULL" in source
    assert "api_key IS NOT NULL" in source
