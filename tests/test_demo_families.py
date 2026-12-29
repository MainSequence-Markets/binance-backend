"""Family isolation for a shared connector deployment."""

from uuid import uuid4

import pytest

from binance_connectors.account import key_requests
from binance_connectors.account import provider_account_details as details


def test_futures_does_not_consume_spot_agent_requests(monkeypatch):
    monkeypatch.setattr(key_requests, "FAMILY", "usdm")
    monkeypatch.setattr(
        key_requests, "_start_engine", lambda: pytest.fail("unexpected database read")
    )
    assert key_requests.list_pending_account_key_requests("person") == []
    with pytest.raises(LookupError):
        key_requests.get_own_account_key_request(uuid4(), requester_uid="person")
    with pytest.raises(ValueError, match="Spot"):
        key_requests.create_account_key_request(
            requester_uid="person", action="register", environment="paper"
        )


@pytest.mark.parametrize("model", [details.SpotAccountDetails, details.UsdmAccountDetails])
def test_family_predicate_only_includes_local_accounts(monkeypatch, model):
    from sqlalchemy import Column, MetaData, Table, Uuid, create_engine, select

    engine = create_engine("sqlite://")
    metadata = MetaData()
    portfolios = Table("portfolios", metadata, Column("account_uid", Uuid))
    ids = {details.SpotAccountDetails: uuid4(), details.UsdmAccountDetails: uuid4()}
    accounts = {m: Table(m.__table__.name, metadata, Column("account_uid", Uuid)) for m in ids}
    metadata.create_all(engine)
    monkeypatch.setattr(details, "ProviderAccountDetails", model)
    with engine.begin() as conn:
        for m, uid in ids.items():
            conn.execute(accounts[m].insert().values(account_uid=uid))
            conn.execute(portfolios.insert().values(account_uid=uid))
        conn.execute(portfolios.insert().values(account_uid=uuid4()))
        query = select(portfolios.c.account_uid).where(
            details.family_account_filter(portfolios.c.account_uid)
        )
        assert conn.scalars(query).all() == [ids[model]]


@pytest.mark.parametrize("family", ["spot", "usdm"])
def test_demo_prompt_only_sends_paper_to_matching_release(monkeypatch, family, capsys):
    from unittest.mock import Mock

    from scripts import register_demo_account as prompt

    release = Mock()
    uid = uuid4()
    config = Mock()
    config.json.return_value = {
        "account_family": family,
        "paper_environment": "binance_demo",
        "organization_environment_name": "Testing",
    }
    created = Mock(status_code=201)
    created.json.return_value = {"uid": str(uid)}
    release.request.side_effect = [config, created]
    monkeypatch.setattr(prompt.getpass, "getpass", Mock(side_effect=["test-id", "test-value"]))
    assert prompt.register(family, release) == uid
    call = release.request.call_args
    assert call.args == ("POST", "/v1/accounts")
    assert call.kwargs["json"] == {
        "environment": "paper",
        "credentials": {"source": "managed", "api_key": "test-id", "secret_key": "test-value"},
    }
    assert not call.kwargs["idempotent"] and not call.kwargs["allow_redirects"]
    assert "test-" not in str(capsys.readouterr())


@pytest.mark.parametrize(
    "market,mode", [("usdm", "binance_demo"), ("spot", "testnet"), ("spot", None)]
)
def test_wrong_release_fails_before_prompt(monkeypatch, market, mode):
    from unittest.mock import Mock

    from scripts import register_demo_account as prompt

    release = Mock()
    release.request.return_value.json.return_value = {
        "account_family": market,
        "paper_environment": mode,
    }
    monkeypatch.setattr(prompt.getpass, "getpass", lambda *_: pytest.fail("unexpected prompt"))
    with pytest.raises(RuntimeError, match="profile"):
        prompt.register("spot", release)
    release.request.assert_called_once()
