"""Exercise the release driver against synthetic responses and the packaged request schemas."""

import json
from uuid import uuid4

import httpx
import pytest
from ms_markets_connectors.contracts.resources import SignalDefinitionCreateRequest

from binance_connectors.api.app import schemas
from binance_connectors.operations import lifecycle_check as check


def profile(family):
    return {
        "account_family": family,
        "paper_environment": "binance_demo",
        "migrated_market_data_profiles": [f"1d/{family}/raw"],
    }


@pytest.mark.parametrize("family", ["spot", "usdm"])
def test_release_driver_uses_existing_registration_and_retires_only_its_own_rows(
    monkeypatch, family
):
    monkeypatch.setattr(check, "FAMILY", family)
    monkeypatch.setattr(check.time, "sleep", lambda delay: None)
    account, definition, rule = [str(uuid4()) for _ in range(3)]
    created = []
    retired = []
    jobs = {}
    polled = set()

    def respond(request):
        path = request.url.path.removeprefix("/v1/")
        key = (request.method, path)
        payload = json.loads(request.content) if request.content else None

        def ok(data, status=200):
            return httpx.Response(status, json=data)

        if key == ("GET", "project-state/configuration"):
            return ok(profile(family))
        if key == ("GET", f"accounts/{account}"):
            return ok(
                dict(
                    account_uid=account, account_is_active=True, is_paper=True, currency=check.QUOTE
                )
            )
        if key == ("POST", f"accounts/{account}/actions/sync"):
            return ok({"status": "succeeded"})
        if request.method == "POST" and path in (
            "assets/registration/execute",
            "assets/registration/plan",
        ):
            validated = schemas.AssetRegistrationRequest.model_validate(payload)
            assert validated.account_uid == account
            return ok(
                {
                    "registered_assets": [
                        {"symbol": s, "unique_identifier": f"BINANCE::{uuid4()}"}
                        for s in validated.symbols
                    ]
                }
            )
        if key == ("POST", "signal-definitions"):
            assert SignalDefinitionCreateRequest.model_validate(payload).account_uid == account
            return ok({"uid": definition}, 201)
        if key == ("POST", f"signal-definitions/{definition}/weights"):
            weights = schemas.PortfolioWeightsRequest.model_validate(payload).observations
            assert len(weights) == 2 and weights[0].observed_at < weights[1].observed_at
            return ok({}, 201)
        if key == ("POST", "portfolio-rebalance-configurations"):
            schemas.PortfolioRebalanceConfigurationCreateRequest.model_validate(payload)
            return ok({"uid": rule}, 201)
        if key == ("POST", "portfolio-configurations"):
            config = schemas.PortfolioCreateRequest.model_validate(payload)
            assert config.signal_definition_uid == definition
            assert not config.scheduled and not config.bars.scheduled
            assert config.bars.feed == family
            created.append(str(uuid4()))
            return ok(
                {"configuration": {"uid": created[-1]}, "bars_configuration_uid": str(uuid4())}, 201
            )
        if key == ("GET", f"signal-definitions/{definition}"):
            return ok({"portfolio_count": len(created) - len(retired)})
        if key == ("DELETE", f"portfolio-rebalance-configurations/{rule}"):
            assert retired == created
            return ok({})
        for uid in created:
            root = f"portfolio-configurations/{uid}"
            if key == ("POST", root + "/actions/run"):
                job = str(uuid4())
                jobs[job] = uid
                return ok({"job_run_uid": job, "configuration_uid": uid}, 202)
            if key == ("GET", root):
                return ok(
                    dict(
                        account_uid=account,
                        first_rebalance_recorded=True,
                        weights_effective_recorded=True,
                        canonical_portfolio=dict(materialized=True, total_observation_count=5),
                    )
                )
            if key == ("DELETE", root):
                retired.append(uid)
                return ok(
                    {
                        "portfolio": {"state": "retired"},
                        "signal_definition": {
                            "state": "deleted" if len(retired) == 2 else "followed"
                        },
                    }
                )
        for job, uid in jobs.items():
            if key == ("GET", f"operations/job-runs/{job}"):
                status = "SUCCEEDED" if job in polled else "RUNNING"
                polled.add(job)
                return ok(dict(uid=job, configuration_uid=uid, status=status))
        pytest.fail(f"Unexpected call {key}")

    with httpx.Client(
        base_url="https://check.invalid", transport=httpx.MockTransport(respond)
    ) as client:
        result = check.Lifecycle(client, account).execute()
    assert len(retired) == 2 and retired == created
    assert len(jobs) == 2 and set(result["job_runs"]) == polled == set(jobs)


def test_release_driver_rejects_live_registration_before_writing(monkeypatch):
    monkeypatch.setattr(check, "FAMILY", "spot")
    uid = str(uuid4())

    def respond(request):
        assert request.method == "GET"
        if request.url.path.endswith("/project-state/configuration"):
            return httpx.Response(200, json=profile("spot"))
        return httpx.Response(200, json=dict(account_uid=uid, is_paper=False))

    with httpx.Client(
        base_url="https://check.invalid", transport=httpx.MockTransport(respond)
    ) as client:
        with pytest.raises(check.CheckFailed, match="paper"):
            check.Lifecycle(client, uid).execute()


@pytest.mark.parametrize(
    "override",
    [
        {"account_family": "spot"},
        {"paper_environment": "testnet"},
        {"migrated_market_data_profiles": ["1d/spot/raw"]},
    ],
)
def test_driver_stops_before_touching_an_unconfirmed_account(monkeypatch, override):
    monkeypatch.setattr(check, "FAMILY", "usdm")

    def respond(request):
        assert request.method == "GET" and request.url.path == "/v1/project-state/configuration"
        return httpx.Response(200, json={**profile("usdm"), **override})

    with httpx.Client(
        base_url="https://check.invalid", transport=httpx.MockTransport(respond)
    ) as client:
        with pytest.raises(check.CheckFailed, match="Demo market"):
            check.Lifecycle(client, uuid4()).execute()
