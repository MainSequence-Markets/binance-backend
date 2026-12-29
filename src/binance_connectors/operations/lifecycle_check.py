"""Exercise an isolated paper release as its caller. No keys, target edits or orders."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from uuid import UUID, uuid4

import httpx

from binance_connectors.settings import FAMILY, QUOTE


class CheckFailed(RuntimeError):
    """Report a failed stage without returning request or response content."""


def check(condition, message):
    if not condition:
        raise CheckFailed(message)


class Lifecycle:
    def __init__(self, client, account_uid):
        self.client = client
        self.account = str(UUID(str(account_uid)))
        self.run = f"binance_check_{uuid4().hex[:12]}"
        self.timings = []
        self.stage = "account"

    def request(self, method, path, body=None, *, status=200):
        start = time.monotonic()
        result = self.client.request(method, "/v1/" + path, json=body)
        self.timings.append(
            {"stage": self.stage, "method": method, "seconds": round(time.monotonic() - start, 3)}
        )
        check(result.status_code == status, f"{self.stage} returned HTTP {result.status_code}")
        return result.json()

    def job(self, configuration):
        self.stage = "portfolio run"
        launched = self.request(
            "POST", f"portfolio-configurations/{configuration}/actions/run", status=202
        )
        check(launched["configuration_uid"] == configuration, "Wrong portfolio accepted")
        uid = str(UUID(launched["job_run_uid"]))
        deadline = time.monotonic() + 1800
        while True:
            result = self.request("GET", f"operations/job-runs/{uid}")
            check(
                result["uid"] == uid and result["configuration_uid"] == configuration,
                "Wrong JobRun",
            )
            if result["status"] == "SUCCEEDED":
                break
            check(
                result["status"] not in {"FAILED", "ABORTED", "CANCELLED"}, "Portfolio Job failed"
            )
            check(time.monotonic() < deadline, "Portfolio Job timed out")
            time.sleep(5)
        detail = self.request("GET", f"portfolio-configurations/{configuration}")
        check(detail["account_uid"] == self.account, "Wrong portfolio owner")
        check(
            detail["first_rebalance_recorded"] and detail["weights_effective_recorded"],
            "Missing effective weights",
        )
        series = detail["canonical_portfolio"]
        check(
            series["materialized"] and series["total_observation_count"] > 0,
            "Missing published values",
        )
        return uid

    def execute(self):
        profile = self.request("GET", "project-state/configuration")
        check(
            profile.get("account_family") == FAMILY
            and profile.get("paper_environment") == "binance_demo"
            and f"1d/{FAMILY}/raw" in profile.get("migrated_market_data_profiles", []),
            "Expected the selected Binance Demo market and daily bars profile",
        )
        account_path = f"accounts/{self.account}"
        account = self.request("GET", account_path)
        check(
            account["account_uid"] == self.account
            and account["is_paper"] is True
            and account["account_is_active"] is True,
            "Expected an active paper account",
        )
        check(account["currency"] == QUOTE, "Unexpected account currency")
        self.stage = "account sync"
        sync = self.request("POST", account_path + "/actions/sync")
        check(sync["status"] == "succeeded", "Account sync failed")
        self.stage = "assets"
        symbols = ["BTC" + QUOTE, "ETH" + QUOTE]
        payload = {"account_uid": self.account, "symbols": symbols}
        self.request("POST", "assets/registration/plan", payload)
        records = self.request("POST", "assets/registration/execute", payload)["registered_assets"]
        identifiers = {row["symbol"]: row["unique_identifier"] for row in records}
        check(
            set(identifiers) == set(symbols) and len(set(identifiers.values())) == 2,
            "Expected both instruments",
        )
        self.stage = "definition"
        definition = self.request(
            "POST",
            "signal-definitions",
            {"account_uid": self.account, "key": self.run, "name": self.run},
            status=201,
        )
        definition_path = "signal-definitions/" + str(UUID(definition["uid"]))
        day = dt.datetime.now(dt.UTC).replace(hour=12, minute=0, second=0, microsecond=0)
        first, second = (identifiers[s] for s in symbols)
        observations = [
            {
                "observed_at": (day - dt.timedelta(days=days)).isoformat(),
                "weights": {first: w, second: 1 - w},
            }
            for days, w in ((6, 0.5), (3, 0.25))
        ]
        self.request(
            "POST", definition_path + "/weights", {"observations": observations}, status=201
        )
        self.stage = "portfolios"
        rule = self.request(
            "POST", "portfolio-rebalance-configurations", {"name": self.run}, status=201
        )
        rule_uid = str(UUID(rule["uid"]))
        created = [
            self.request(
                "POST",
                "portfolio-configurations",
                {
                    "name": self.run + "_" + suffix,
                    "account_uid": self.account,
                    "signal_definition_uid": definition["uid"],
                    "rebalance_configuration_uid": rule_uid,
                    "scheduled": False,
                    "bars": {"feed": FAMILY, "scheduled": False},
                },
                status=201,
            )
            for suffix in ("a", "b")
        ]
        configs = [str(UUID(item["configuration"]["uid"])) for item in created]
        check(
            len(set(configs)) == 2 and len({p["bars_configuration_uid"] for p in created}) == 2,
            "Expected independent portfolio configurations and bars",
        )
        jobs = [self.job(uid) for uid in configs]
        self.stage = "retirement"
        for index, uid in enumerate(configs):
            result = self.request("DELETE", f"portfolio-configurations/{uid}")
            check(result["portfolio"]["state"] == "retired", "Missing Markets retirement")
            if index == 0:
                remaining = self.request("GET", definition_path)
                check(remaining["portfolio_count"] == 1, "Shared definition lost its follower")
            else:
                check(result["signal_definition"]["state"] == "deleted", "Definition still in use")
        self.request("DELETE", f"portfolio-rebalance-configurations/{rule_uid}")
        return {"run": self.run, "job_runs": jobs, "calls": self.timings}


def release_client(release_uid):
    from mainsequence.client import ResourceRelease
    from mainsequence.client.utils import SessionJWTAuthProvider

    release = ResourceRelease(uid=str(release_uid), release_kind="fastapi")

    def access():
        value = release.wait_for_runtime_access(wait_timeout_seconds=300).access or {}
        check(value.get("rpc_url") and value.get("token"), "Release access unavailable")
        return value

    initial = access()
    base = initial["rpc_url"].rstrip("/")

    class SignedIn(httpx.Auth):
        def __init__(self):
            self.issued = time.monotonic()
            self.token = initial["token"]

        def auth_flow(self, request):
            if time.monotonic() - self.issued > 20:
                new = access()
                check(new["rpc_url"].rstrip("/") == base, "Release endpoint changed")
                self.token = new["token"]
                self.issued = time.monotonic()
            request.headers.update(
                SessionJWTAuthProvider(access_token=self.token, refresh_token="").get_headers()
            )
            yield request

    return httpx.Client(base_url=base, auth=SignedIn(), timeout=180.0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-uid", required=True, type=UUID)
    parser.add_argument("--account-uid", required=True, type=UUID)
    args = parser.parse_args(argv)
    run = None
    try:
        with release_client(args.release_uid) as client:
            run = Lifecycle(client, args.account_uid)
            print(json.dumps(run.execute()))
        return 0
    except Exception as error:
        print(
            json.dumps(
                {
                    "run": run.run if run else None,
                    "stage": run.stage if run else "access",
                    "error": str(error) if isinstance(error, CheckFailed) else type(error).__name__,
                }
            )
        )
        return 1


def run_platform_job():
    return main()
