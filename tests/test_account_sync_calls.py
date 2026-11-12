"""How many calls a holdings sync and a registration make (issue #16, ms-markets ADR 0051).

A sync of a known account reads its registration once (the Markets ``Account`` and the detail row),
reads Binance, and makes one Markets call, ``registerAccount``; it writes the detail row only when a
column changed. A registration is one ``registerAccount`` plus the detail-row write, answered
without a read-back. The bulk capture reads every selected account in one batch.

``MarketsDouble`` stands in for the Markets API as ms-markets' remote row backend, so every Markets
row call any code makes is recorded, and for the connector's own detail tables. Routes run through
the SDK's real local request identity (``local_caller``); Binance answers from a fixed payload.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from api.app.caller_context import VOUCHING_CALLERS_ENV
from api.app.main import create_app
from conftest import CALLER_UID
from fastapi.testclient import TestClient

from src.account import build_account_unique_identifier
from src.account.services import BinanceCredentials

KEY = "AKIAEXAMPLEKEY"
SECRET = "hunter2-secret"
SPOT_UID = "11111111-1111-4111-8111-111111111111"
FUTURES_UID = "22222222-2222-4222-8222-222222222222"
GATEWAY_UID = "77777777-7777-4777-8777-777777777777"
PERSON_ID = "person-0001"

SPOT_PAYLOAD = {
    "makerCommission": 10,
    "takerCommission": 10,
    "buyerCommission": 0,
    "sellerCommission": 0,
    "canTrade": True,
    "canWithdraw": True,
    "canDeposit": True,
    "brokered": False,
    "requireSelfTradePrevention": False,
    "updateTime": 1762689600000,
    "accountType": "SPOT",
    "permissions": ["SPOT"],
    "balances": [
        {"asset": "BTC", "free": "0.5", "locked": "0.25"},
        {"asset": "USDT", "free": "100", "locked": "0"},
        {"asset": "ETH", "free": "0", "locked": "0"},
    ],
}
FUTURES_PAYLOAD = {
    "feeTier": 0,
    "canTrade": True,
    "canDeposit": True,
    "canWithdraw": True,
    "updateTime": 1762689600000,
    "multiAssetsMargin": False,
    "tradeGroupId": -1,
    "totalWalletBalance": "40.0",
    "assets": [{"asset": "USDT", "walletBalance": "40.0"}],
    "positions": [],
}
PAYLOADS = {"spot": SPOT_PAYLOAD, "usdm_futures": FUTURES_PAYLOAD}


def _identifier(family: str) -> str:
    return build_account_unique_identifier(account_family=family, api_key=KEY)


def _account(uid: str, family: str, **fields: Any) -> dict[str, Any]:
    return {
        "uid": uid,
        "unique_identifier": _identifier(family),
        "account_name": "Treasury",
        "is_paper": False,
        "account_is_active": True,
        "metadata_json": {"provider": "binance", "account_family": family},
        **fields,
    }


def _stored_detail(uid: str, family: str, payload: dict[str, Any], **owner: str) -> dict[str, Any]:
    """The detail row as the MetaTables API answers it after a capture of ``payload``."""

    from src.account import services

    snapshot = services.BinanceAccountSnapshot(
        account_family=family,
        api_key_fingerprint=BinanceCredentials(KEY, SECRET).fingerprint,
        balances=[],
        raw_payload=services._strip_balances(payload),
    )
    _, values = services._detail_table_and_values(
        snapshot, account_unique_identifier=_identifier(family)
    )
    return {
        "account_uid": uid,
        **values,
        # The API answers a datetime as text and keeps the credential envelopes opaque.
        "update_time": values["update_time"].isoformat().replace("+00:00", "Z"),
        "api_key": "sealed-key",
        "api_secret": "sealed-secret",
        "credentials_updated_at": "2026-11-01T00:00:00Z",
        "credentials_updated_by_user_uid": CALLER_UID,
        "owner_gateway_uid": owner.get("gateway_uid", CALLER_UID),
        "owner_user_uid": owner.get("user_uid", CALLER_UID),
    }


class MarketsDouble:
    """The Markets API and the connector's detail tables, recording every call made to them.

    ``markets`` lists the Markets calls (row calls and ``registerAccount``) and ``tables`` the reads
    and writes of the detail tables, in order.
    """

    def __init__(self, accounts: dict[str, dict[str, Any]], details: dict[str, dict[str, Any]]):
        self.accounts = accounts
        self.details = details
        self.markets: list[str] = []
        self.tables: list[str] = []
        self.registrations: list[Any] = []
        self.detail_writes: list[dict[str, Any]] = []
        self.binance: list[str] = []
        self.conflict: str | None = None
        self.client = self

    # ms-markets' RemoteBackend: one row call.
    def call(self, resource: str, operation: str, arguments: dict[str, Any]) -> Any:
        self.markets.append(f"{resource}.{operation}")
        if (resource, operation) == ("account", "get_by_uid"):
            return self.accounts.get(str(arguments["uid"]))
        if (resource, operation) == ("account", "filter"):
            return [self.accounts[uid] for uid in arguments["uid__in"] if uid in self.accounts]
        if (resource, operation) == ("account-holdings-set", "upsert"):
            return {"uid": str(uuid.uuid4()), **arguments}
        raise AssertionError(f"Unexpected Markets row call {resource}.{operation}")

    # msm.client.MarketsClient.register_account, validated with ms-markets' own request model.
    def register_account(self, request: Any) -> Any:
        from msm.api.accounts import AccountRegistrationRequest, AccountRegistrationResponse
        from msm.api.remote import MarketsConflictError

        payload = AccountRegistrationRequest.model_validate(dict(request))
        self.markets.append("registerAccount")
        self.registrations.append(payload)
        if self.conflict is not None:
            raise MarketsConflictError(self.conflict)
        identifier = payload.account.unique_identifier
        account = next(
            (row for row in self.accounts.values() if row["unique_identifier"] == identifier),
            {"uid": str(uuid.uuid4()), "unique_identifier": identifier},
        )
        account.update(payload.account.model_dump(exclude_none=True))
        self.accounts[str(account["uid"])] = account
        return AccountRegistrationResponse.model_validate(
            {
                "account": account,
                "asset_uids": {asset.unique_identifier: uuid.uuid4() for asset in payload.assets},
                # The same set for the same account and date: the call is idempotent on them.
                "holdings_set_uid": uuid.uuid5(
                    uuid.NAMESPACE_URL, f"{identifier}@{payload.holdings_date.isoformat()}"
                ),
                "holdings_date": payload.holdings_date,
            }
        )

    # The connector's own detail tables.
    def get_model_by_uid(self, context, *, model, uid):
        self.tables.append("detail.get")
        row = self.details.get(str(uid))
        return {"rows": [dict(row)] if row is not None else []}

    def execute_markets_operation(self, statement, *, context=None, **kwargs):
        self.tables.append("detail.select")
        column = statement.whereclause.left.key
        wanted = statement.whereclause.right.value
        wanted = {str(value) for value in wanted} if isinstance(wanted, list) else {wanted}
        key = "account_uid" if column == "account_uid" else "account_unique_identifier"
        table = statement.get_final_froms()[0].name
        return {
            "rows": [
                dict(row)
                for row in self.details.values()
                if str(row[key]) in wanted and _table(row["account_family"]) == table
            ]
        }

    def update_model(self, context, *, model, uid, values, returning):
        self.tables.append("detail.update")
        self.detail_writes.append(dict(values))
        self.details[str(uid)].update(values)
        return {"rows": []}

    def upsert_model(self, context, *, model, values, conflict_columns):
        self.tables.append("detail.upsert")
        self.detail_writes.append(dict(values))
        self.details[str(values["account_uid"])] = dict(values)
        return {"rows": []}


def _table(family: str) -> str:
    from src.account.services import detail_model_for_family

    return detail_model_for_family(family).__table__.name


@pytest.fixture
def markets(monkeypatch) -> MarketsDouble:
    from api.app.services import accounts
    from msm.api.remote import use_remote_backend
    from msm.repositories import base, crud

    import src.assets.msm_runtime as msm_runtime
    from src.account import services

    double = MarketsDouble(
        accounts={
            SPOT_UID: _account(SPOT_UID, "spot"),
            FUTURES_UID: _account(FUTURES_UID, "usdm_futures"),
        },
        details={
            SPOT_UID: _stored_detail(SPOT_UID, "spot", SPOT_PAYLOAD),
            FUTURES_UID: _stored_detail(FUTURES_UID, "usdm_futures", FUTURES_PAYLOAD),
        },
    )
    use_remote_backend(double)
    monkeypatch.setattr(accounts, "_context", lambda: "runtime-context")
    monkeypatch.setattr(accounts, "get_model_by_uid", double.get_model_by_uid)
    monkeypatch.setattr(crud, "get_model_by_uid", double.get_model_by_uid)
    monkeypatch.setattr(crud, "update_model", double.update_model)
    monkeypatch.setattr(crud, "upsert_model", double.upsert_model)
    monkeypatch.setattr(base, "compile_markets_statement", lambda statement, **kwargs: statement)
    monkeypatch.setattr(base, "execute_markets_operation", double.execute_markets_operation)
    for name in ("create_spot_markets_runtime", "create_futures_markets_runtime"):
        monkeypatch.setattr(
            msm_runtime, name, lambda **kwargs: SimpleNamespace(context="runtime-context")
        )

    # The envelopes open only for the row the registration read; nothing else is decrypted.
    def credentials_from_detail_row(row, *, detail_model, account_uid):
        assert row["api_key"] == "sealed-key", "credentials come from the registration read"
        return BinanceCredentials(KEY, SECRET)

    monkeypatch.setattr(services, "credentials_from_detail_row", credentials_from_detail_row)

    # Binance answers each family's payload; ``binance`` counts the signed reads.
    def signed_get(*, root_url, path, api_key, api_secret, **kwargs):
        family = "spot" if path == "/api/v3/account" else "usdm_futures"
        double.binance.append(family)
        return json.loads(json.dumps(PAYLOADS[family]))

    monkeypatch.setattr(services, "_signed_get", signed_get)
    return double


@pytest.fixture
def client(local_caller):
    with TestClient(create_app(attach_runtime=False)) as test_client:
        yield SimpleNamespace(
            post=lambda path, **kwargs: test_client.post(
                path, headers=local_caller.headers, **kwargs
            )
        )


# --- Sync ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(("uid", "family"), [(SPOT_UID, "spot"), (FUTURES_UID, "usdm_futures")])
def test_a_sync_of_a_known_account_is_one_read_and_one_markets_call(
    markets, client, uid, family
) -> None:
    response = client.post(f"/v1/accounts/{uid}/actions/sync")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "succeeded", response.text
    # One registration read (the Account, then its detail row), one registerAccount, and no
    # detail write: Binance reported nothing new.
    assert markets.markets == ["account.get_by_uid", "registerAccount"]
    assert markets.tables == ["detail.get"]
    assert markets.binance == [family]


def test_a_sync_writes_only_the_detail_columns_that_changed(markets, client, monkeypatch) -> None:
    monkeypatch.setitem(PAYLOADS, "spot", {**SPOT_PAYLOAD, "canTrade": False})

    first = client.post(f"/v1/accounts/{SPOT_UID}/actions/sync")
    again = client.post(f"/v1/accounts/{SPOT_UID}/actions/sync")

    assert first.json()["status"] == again.json()["status"] == "succeeded"
    assert markets.markets == ["account.get_by_uid", "registerAccount"] * 2
    # The change is written once, as the changed columns only; the repeat finds nothing to write.
    assert markets.tables == ["detail.get", "detail.update", "detail.get"]
    assert set(markets.detail_writes[0]) == {"can_trade", "raw_account_payload"}
    assert markets.detail_writes[0]["can_trade"] is False


def test_a_sync_sends_the_account_as_it_is_with_its_currencies_and_positions(
    markets, client
) -> None:
    # A deactivated account that still holds its keys syncs and stays deactivated.
    markets.accounts[SPOT_UID].update(account_is_active=False, is_paper=True, account_name="Desk")

    response = client.post(f"/v1/accounts/{SPOT_UID}/actions/sync")

    assert response.json()["status"] == "succeeded", response.text
    [request] = markets.registrations
    assert request.account.model_dump() == {
        "unique_identifier": _identifier("spot"),
        "account_name": "Desk",
        "is_paper": True,
        "account_is_active": False,
    }
    assert request.overwrite is True
    assert request.cash_currency is None
    assert [
        (asset.unique_identifier, asset.asset_type.asset_type, asset.snapshot.ticker)
        for asset in request.assets
    ] == [("BTC__BINANCE", "currency", "BTC"), ("USDT__BINANCE", "currency", "USDT")]
    assert [
        (position.asset_identifier, float(position.quantity), position.direction)
        for position in request.positions
    ] == [("BTC__BINANCE", 0.75, 1), ("USDT__BINANCE", 100.0, 1)]
    assert response.json()["result"]["holdings_rows"] == 2


def test_a_repeated_sync_at_the_same_time_answers_the_same_holdings_set(markets) -> None:
    from api.app.services import accounts

    when = dt.datetime(2026, 11, 12, 9, 30, tzinfo=dt.timezone.utc)
    registration = accounts.read_registration(SPOT_UID)
    results = [
        accounts.sync_binance_account(
            account=registration.account,
            detail_row=registration.stored_detail,
            snapshot_time=when,
        )
        for _ in range(2)
    ]

    assert results[0].holdings_set_uid == results[1].holdings_set_uid
    assert [request.holdings_date for request in markets.registrations] == [when, when]
    assert "detail.update" not in markets.tables


@pytest.mark.parametrize("path", ["holdings/actions/capture", "actions/refresh"])
def test_capture_and_refresh_make_the_same_calls_and_read_nothing_back(
    markets, client, path
) -> None:
    response = client.post(f"/v1/accounts/{SPOT_UID}/{path}")

    assert response.status_code == 200, response.text
    assert markets.markets == ["account.get_by_uid", "registerAccount"]
    assert markets.tables == ["detail.get"]
    if path == "actions/refresh":
        body = response.json()
        assert body["uid"] == SPOT_UID
        assert body["has_credentials"] is True
        assert body["can_trade"] is True
        assert "sealed" not in response.text


def test_an_account_without_balances_records_an_empty_holdings_set(
    markets, client, monkeypatch
) -> None:
    monkeypatch.setitem(PAYLOADS, "spot", {**SPOT_PAYLOAD, "balances": []})

    response = client.post(f"/v1/accounts/{SPOT_UID}/actions/sync")

    assert response.json()["status"] == "succeeded", response.text
    # registerAccount takes at least one position; the empty set is still one Markets call.
    assert markets.markets == ["account.get_by_uid", "account-holdings-set.upsert"]
    assert response.json()["result"]["holdings_rows"] == 0


def test_a_markets_conflict_is_a_readable_failure_that_names_nothing(markets, client) -> None:
    markets.conflict = (
        "Existing assets keep their asset_type; 'BTC__BINANCE' is 'crypto', not 'currency'."
    )

    synced = client.post(f"/v1/accounts/{SPOT_UID}/actions/sync")
    captured = client.post(f"/v1/accounts/{SPOT_UID}/holdings/actions/capture")

    operation = synced.json()
    assert operation["status"] == "failed"
    assert operation["error"]["code"] == "account_registration_conflict"
    assert operation["error"]["retryable"] is False
    assert captured.status_code == 409
    assert captured.json()["detail"]["code"] == "account_registration_conflict"
    for text in (synced.text, captured.text):
        assert "BTC__BINANCE" not in text and "crypto" not in text
    assert markets.tables == ["detail.get", "detail.get"]


# --- Bulk capture -------------------------------------------------------------------------------


def test_the_bulk_capture_reads_every_account_once(markets, client) -> None:
    body = {"selection": {"mode": "explicit", "uids": [SPOT_UID, FUTURES_UID]}, "options": {}}

    response = client.post("/v1/accounts/actions/capture-holdings", json=body)

    assert response.status_code == 200, response.text
    assert [item["account_uid"] for item in response.json()["results"]] == [SPOT_UID, FUTURES_UID]
    # One Markets read for both accounts, one detail read per family, then one call per account.
    assert markets.markets == ["account.filter", "registerAccount", "registerAccount"]
    assert markets.tables == ["detail.select", "detail.select"]
    assert markets.binance == ["spot", "usdm_futures"]


def test_the_bulk_preflight_blocks_an_unknown_account_from_the_same_batch(
    markets, client
) -> None:
    unknown = "99999999-9999-4999-8999-999999999999"
    body = {"selection": {"mode": "explicit", "uids": [SPOT_UID, unknown]}, "options": {}}

    preflight = client.post("/v1/accounts/actions/capture-holdings/preflight", json=body)
    capture = client.post("/v1/accounts/actions/capture-holdings", json=body)

    assert preflight.json()["allowed"] is False
    assert preflight.json()["matched_count"] == 1
    assert capture.status_code == 409
    assert markets.markets == ["account.filter", "account.filter"]
    assert markets.binance == []


# --- Registration -------------------------------------------------------------------------------


def test_registration_is_one_markets_call_and_one_detail_write(markets, client) -> None:
    del markets.accounts[SPOT_UID], markets.details[SPOT_UID]

    response = client.post(
        "/v1/accounts",
        json={"account_name": "Treasury", "api_key": KEY, "api_secret": SECRET},
    )

    assert response.status_code == 201, response.text
    # The owner check reads the detail row for this key, then one registerAccount and one upsert;
    # the answer comes from Markets' account row and the values written, not a read-back.
    assert markets.markets == ["registerAccount"]
    assert markets.tables == ["detail.select", "detail.upsert"]
    body = response.json()
    assert body["unique_identifier"] == _identifier("spot")
    assert body["account_family"] == "spot"
    assert body["account_is_active"] is True
    assert body["has_credentials"] is True
    assert body["owner"] == {"gateway_uid": CALLER_UID, "user_uid": CALLER_UID}
    assert KEY not in response.text and SECRET not in response.text
    [request] = markets.registrations
    assert request.account.account_is_active is True


def test_a_registration_conflict_is_409(markets, client) -> None:
    markets.conflict = "Existing assets keep their asset_type; 'BTC__BINANCE' is 'crypto'."

    response = client.post("/v1/accounts", json={"api_key": KEY, "api_secret": SECRET})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "account_registration_conflict"
    assert "BTC__BINANCE" not in response.text
    assert "detail.upsert" not in markets.tables


# --- A vouched call -----------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["actions/sync", "holdings/actions/capture", "actions/refresh"])
def test_a_vouched_capture_reuses_the_access_checks_read(
    markets, monkeypatch, local_caller, path
) -> None:
    monkeypatch.setenv(
        VOUCHING_CALLERS_ENV,
        json.dumps([{"caller_uid": CALLER_UID, "segment": "acme", "gateway_uids": [GATEWAY_UID]}]),
    )
    markets.details[SPOT_UID].update(owner_gateway_uid=GATEWAY_UID, owner_user_uid=PERSON_ID)
    baggage = (
        f"mainsequence.acme.external_user_gateway={GATEWAY_UID},"
        f"mainsequence.acme.external_user_uid={PERSON_ID}"
    )

    with TestClient(create_app(attach_runtime=False)) as test_client:
        response = test_client.post(
            f"/v1/accounts/{SPOT_UID}/{path}",
            headers={**local_caller.headers, "baggage": baggage},
        )

    assert response.status_code == 200, response.text
    # The owner check reads the registration once and the capture uses that read.
    assert markets.markets == ["account.get_by_uid", "registerAccount"]
    assert markets.tables == ["detail.get"]
