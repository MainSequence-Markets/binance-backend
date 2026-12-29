"""Account owners vouched for by trusted applications (ADR 0019).

The API is called through the SDK's real local request identity (``local_caller``), which also
attaches the request's ``baggage`` header to the OpenTelemetry context once the caller is
verified. ``CALLER_UID`` is the vouching caller on the allow-list; ``OTHER_CALLER_UID`` is not.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from conftest import CALLER_UID, OTHER_CALLER_UID
from fastapi.testclient import TestClient
from test_account_services import (
    MANAGED_INPUT,
    StubTradingClient,
    _managed_credentials,
    _markets_account,
    _registration_holdings,
    _stub_account,
)

from binance_connectors.account.ownership import (
    AccountInUseError,
    AccountOwnedByAnotherError,
    AccountOwner,
)
from binance_connectors.account.services import register_binance_account
from binance_connectors.api.app.caller_context import (
    VOUCHING_CALLERS_ENV,
    parse_vouching_callers,
)
from binance_connectors.api.app.identity import acting_owner
from binance_connectors.api.app.main import create_app

ROOT = Path(__file__).resolve().parents[1]
GATEWAY_UID = "77777777-7777-4777-8777-777777777777"
PERSON_ID = "person-0001"
OTHER_PERSON_ID = "person-0002"
SEGMENT = "acme"
GATEWAY_KEY = f"mainsequence.{SEGMENT}.external_user_gateway"
USER_KEY = f"mainsequence.{SEGMENT}.external_user_uid"
PERSON = AccountOwner(gateway_uid=GATEWAY_UID, user_uid=PERSON_ID)
ALLOW_LIST = json.dumps(
    [{"caller_uid": CALLER_UID, "segment": SEGMENT, "gateway_uids": [GATEWAY_UID]}]
)
MANAGED_CREDENTIALS = {
    "source": "managed",
    "api_key": "BINANCE_API_KEY",
    "secret_key": "BINANCE_SECRET_KEY",
}


def baggage(gateway: str | None = GATEWAY_UID, person: str | None = PERSON_ID) -> dict[str, str]:
    members = [
        f"{key}={value}" for key, value in ((GATEWAY_KEY, gateway), (USER_KEY, person)) if value
    ]
    return {"baggage": ",".join(members)} if members else {}


def registration(owner: AccountOwner | None, uid: str = "account-uid") -> dict[str, Any]:
    return {
        "uid": uid,
        "account_uid": uid,
        "unique_identifier": "123__BINANCE_PAPER",
        "account_name": "Paper",
        "is_paper": True,
        "account_is_active": True,
        **(owner.column_values() if owner else {}),
    }


@pytest.fixture
def vouching(monkeypatch: pytest.MonkeyPatch, local_caller) -> SimpleNamespace:
    """The local caller is on the allow-list for one gateway; the other local caller is not."""
    monkeypatch.setenv(VOUCHING_CALLERS_ENV, ALLOW_LIST)
    app = create_app()

    @app.get("/test/acting-owner")
    def probe() -> dict[str, str]:
        owner = acting_owner()
        return {"gateway_uid": owner.gateway_uid, "user_uid": owner.user_uid}

    return SimpleNamespace(
        client=TestClient(app),
        headers=lambda **extra: {**local_caller.headers, **extra},
        other_headers=lambda **extra: {**local_caller.other_headers, **extra},
    )


def test_the_workflow_declares_an_empty_allow_list() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".mainsequence/workflows/binance-connectors-api.yaml").read_text()
    )
    [api] = [resource for resource in workflow["resources"] if resource["key"] == "binance"]
    env = {item["name"]: item["value"] for item in api["spec"]["env_vars"]}
    assert parse_vouching_callers(env[VOUCHING_CALLERS_ENV]) == {}


def _register(owner: AccountOwner | None, existing: dict[str, Any] | None, *, in_use: bool = False):
    """Register through the real service; ``in_use`` is whether configurations run on it."""
    runtime = SimpleNamespace(context=SimpleNamespace())
    client = StubTradingClient(_stub_account(), [], raw={"cash": "1000.50"})
    with (
        patch("binance_connectors.runtime.start_markets_engine", return_value=runtime),
        patch("msm.repositories.crud.upsert_model") as upsert_model,
        _managed_credentials(),
        patch(
            "binance_connectors.account.services._existing_registration", return_value=existing
        ) as read_existing,
        patch(
            "binance_connectors.holdings.services.resolve_account_registration_holdings",
            return_value=_registration_holdings("USDT"),
        ) as resolve_holdings,
        patch(
            "binance_connectors.holdings.services.register_account_holdings",
            return_value=SimpleNamespace(account=_markets_account()),
        ) as register_holdings,
        patch(
            "binance_connectors.account.services._claimed_account_in_use", return_value=in_use
        ) as claimed_in_use,
    ):
        error = None
        try:
            register_binance_account(
                credentials=MANAGED_INPUT, client=client, actor_user_uid=CALLER_UID, owner=owner
            )
        except (AccountOwnedByAnotherError, AccountInUseError) as exc:
            error = exc
    return SimpleNamespace(
        error=error,
        claimed_in_use=claimed_in_use,
        upsert_model=upsert_model,
        read_existing=read_existing,
        resolve_holdings=resolve_holdings,
        register_holdings=register_holdings,
        runtime=runtime,
    )


def test_registering_another_owners_account_writes_nothing() -> None:
    result = _register(AccountOwner.main_sequence_user(CALLER_UID), registration(PERSON))
    assert isinstance(result.error, AccountOwnedByAnotherError)
    result.read_existing.assert_called_once_with(
        result.runtime.context, "010203ABCD__BINANCE_PAPER"
    )
    result.resolve_holdings.assert_not_called()
    result.register_holdings.assert_not_called()
    result.upsert_model.assert_not_called()


@pytest.mark.parametrize(
    "existing", [None, registration(None), registration(PERSON)], ids=["new", "legacy", "same"]
)
def test_a_registration_records_its_owner(existing) -> None:
    result = _register(PERSON, existing)
    assert result.error is None
    values = result.upsert_model.call_args.kwargs["values"]
    assert (values["owner_gateway_uid"], values["owner_user_uid"]) == (GATEWAY_UID, PERSON_ID)
    # The vouching caller stays the Main Sequence author of the keys.
    assert values["credentials_updated_by_user_uid"] == CALLER_UID


def test_a_registration_without_an_owner_leaves_the_recorded_owner_alone() -> None:
    result = _register(None, registration(PERSON))
    assert result.error is None
    # Read once all the same: the same row carries Secret references from before revision 0018.
    result.read_existing.assert_called_once()
    values = result.upsert_model.call_args.kwargs["values"]
    assert "owner_gateway_uid" not in values
    assert "owner_user_uid" not in values


def test_the_api_registers_the_account_for_the_vouched_person(vouching) -> None:
    with patch(
        "binance_connectors.api.app.routers.accounts.create_account_registration",
        return_value=registration(PERSON),
    ) as create:
        answer = vouching.client.post(
            "/v1/accounts",
            json={"environment": "paper", "credentials": MANAGED_CREDENTIALS},
            headers=vouching.headers(**baggage()),
        )
    assert answer.status_code == 201
    assert create.call_args.kwargs["owner"] == PERSON
    assert create.call_args.kwargs["actor_user_uid"] == CALLER_UID
    assert answer.json()["owner"] == {"gateway_uid": GATEWAY_UID, "user_uid": PERSON_ID}


def test_a_main_sequence_users_registration_is_owned_by_that_user(vouching) -> None:
    with patch(
        "binance_connectors.api.app.routers.accounts.create_account_registration",
        return_value=registration(AccountOwner.main_sequence_user(OTHER_CALLER_UID)),
    ) as create:
        vouching.client.post(
            "/v1/accounts",
            json={"environment": "paper", "credentials": MANAGED_CREDENTIALS},
            headers=vouching.other_headers(**baggage()),
        )
    assert create.call_args.kwargs["owner"] == AccountOwner.main_sequence_user(OTHER_CALLER_UID)
    assert not create.call_args.kwargs["owner"].is_external


def test_another_owners_account_answers_409(vouching) -> None:
    with patch(
        "binance_connectors.api.app.routers.accounts.create_account_registration",
        side_effect=AccountOwnedByAnotherError(),
    ):
        answer = vouching.client.post(
            "/v1/accounts",
            json={"environment": "paper", "credentials": MANAGED_CREDENTIALS},
            headers=vouching.headers(**baggage()),
        )
    assert answer.status_code == 409
    assert answer.json()["detail"]["code"] == "account_owned_by_another"


def test_an_external_person_cannot_complete_a_key_request(vouching) -> None:
    with patch("binance_connectors.api.app.routers.accounts.create_account_registration") as create:
        answer = vouching.client.post(
            "/v1/accounts",
            json={
                "environment": "paper",
                "credentials": MANAGED_CREDENTIALS,
                "key_request_uid": "key-request",
            },
            headers=vouching.headers(**baggage()),
        )
    assert answer.status_code == 400
    assert answer.json()["detail"]["code"] == "caller_context_invalid"
    create.assert_not_called()


def test_agent_cannot_submit_credentials():
    from binance_connectors import agent_tools

    with pytest.raises(ValueError):
        agent_tools.manage_account(
            {"operation": "create", "request": {"credentials": MANAGED_CREDENTIALS}}
        )
