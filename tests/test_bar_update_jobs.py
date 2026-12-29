from __future__ import annotations

import json
import runpy
from pathlib import Path

import pytest
import yaml

from binance_connectors.operations import bar_updates
from binance_connectors.operations.bar_updates import (
    BINANCE_BARS_UPDATE_DISPATCHER_EXECUTION_PATH,
    BINANCE_BARS_UPDATE_DISPATCHER_JOB_NAME,
    BINANCE_BARS_UPDATE_EXECUTION_PATH,
    BINANCE_BARS_UPDATE_JOB_NAME,
    BINANCE_BARS_WORKFLOW_PATH,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
C = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


def _dispatcher_main():
    return runpy.run_path(str(PROJECT_ROOT / BINANCE_BARS_UPDATE_DISPATCHER_EXECUTION_PATH))["main"]


def test_bars_dispatcher_entry_point_checks_the_schema_before_any_work(monkeypatch) -> None:
    labels = []
    monkeypatch.setattr(
        "binance_connectors.migrations.schema_gate.skip_if_schema_behind",
        lambda label: labels.append(label) or True,
    )
    monkeypatch.setattr(
        bar_updates,
        "run_bars_dispatcher_job",
        lambda argv: pytest.fail("dispatched while the schema was behind"),
    )

    assert _dispatcher_main()(["--scheduled"]) == 0
    assert labels == ["Binance bars update dispatcher Job"]


@pytest.mark.parametrize(("failed", "exit_code"), [([], 0), ([{"configuration_uid": C}], 1)])
def test_bars_dispatcher_entry_point_prints_the_summary_and_fails_on_a_failed_start(
    monkeypatch, capsys, failed, exit_code
) -> None:
    monkeypatch.setattr(
        "binance_connectors.migrations.schema_gate.skip_if_schema_behind", lambda label: False
    )
    monkeypatch.setattr(
        bar_updates,
        "run_bars_dispatcher_job",
        lambda argv: {"kind": "bars", "argv": list(argv), "launched": [], "failed": failed},
    )

    assert _dispatcher_main()(["--scheduled"]) == exit_code
    printed = json.loads(capsys.readouterr().out)
    assert (printed["kind"], printed["argv"]) == ("bars", ["--scheduled"])


def _crontab_time(resource: dict) -> tuple[int, int]:
    schedule = resource["spec"]["task_schedule"]["schedule"]
    assert (schedule["type"], schedule["timezone"]) == ("crontab", "UTC")
    minute, hour, *days = schedule["expression"].split()
    assert days == ["*", "*", "*"]
    return int(hour), int(minute)


def test_api_and_dispatcher_run_the_same_bars_launcher() -> None:
    workflow = yaml.safe_load((PROJECT_ROOT / BINANCE_BARS_WORKFLOW_PATH).read_text())
    resources = {resource["key"]: resource for resource in workflow["resources"]}
    [worker] = [
        resource
        for resource in resources.values()
        if resource["spec"].get("name") == BINANCE_BARS_UPDATE_JOB_NAME
    ]
    assert worker["spec"]["execution_path"] == BINANCE_BARS_UPDATE_EXECUTION_PATH
    assert (PROJECT_ROOT / BINANCE_BARS_UPDATE_EXECUTION_PATH).is_file()
    for caller in ("binance", "binance-bars-update-dispatcher"):
        grants = resources[caller]["access"]["resources"]
        assert {"key": worker["key"], "policy": "runner"} in grants


def test_workflow_declares_the_bars_dispatcher_beside_the_bars_job() -> None:
    workflow = yaml.safe_load((PROJECT_ROOT / BINANCE_BARS_WORKFLOW_PATH).read_text())
    resources = {resource["key"]: resource for resource in workflow["resources"]}
    job = resources["binance-bars-worker"]
    dispatcher = resources["binance-bars-update-dispatcher"]

    # `access.resources` names only this file's resources, so the dispatcher lives beside the Job.
    assert {"binance-bars-worker", "binance-bars-update-dispatcher"} <= resources.keys()
    assert dispatcher["kind"] == "job"
    assert dispatcher["spec"]["name"] == BINANCE_BARS_UPDATE_DISPATCHER_JOB_NAME
    assert dispatcher["spec"]["execution_path"] == BINANCE_BARS_UPDATE_DISPATCHER_EXECUTION_PATH
    assert (PROJECT_ROOT / BINANCE_BARS_UPDATE_DISPATCHER_EXECUTION_PATH).is_file()
    for key in ("cpu_request", "memory_request", "max_runtime_seconds", "spot"):
        assert dispatcher["spec"][key] == job["spec"][key]
    assert dispatcher["spec"]["automatic_redeployment"] == {"enabled": True, "tag_regex": None}
    assert dispatcher["spec"]["scheduled_command_args"] == ["--scheduled"]
    # It may run only the bars Job, and it opens no account keys.
    assert dispatcher["access"] == {
        "branches": [
            {"repository": "MetaTables", "policy": "reader"},
            {"repository": "ms-markets-backend", "policy": "reader"},
        ],
        "resources": [{"key": "binance-bars-worker", "policy": "runner"}],
    }
    # The bars Job keeps manual runs only.
    assert job["spec"].get("task_schedule") is None
    assert not job["spec"].get("scheduled_command_args")


def test_bars_dispatch_runs_after_utc_midnight_and_before_the_portfolio() -> None:
    bars = yaml.safe_load((PROJECT_ROOT / BINANCE_BARS_WORKFLOW_PATH).read_text())
    api = yaml.safe_load(
        (PROJECT_ROOT / ".mainsequence/workflows/binance-connectors-api.yaml").read_text()
    )
    by_key = {resource["key"]: resource for resource in [*bars["resources"], *api["resources"]]}

    # Wait for the exchange's daily files and keep two hours between each pair.
    for prefix, hour in (("binance", 5), ("binance-usdm", 13)):
        prices = by_key[f"{prefix}-bars-update-dispatcher"]
        portfolios = by_key[f"{prefix}-portfolio-dispatcher"]
        assert _crontab_time(prices) == (hour, 0)
        assert _crontab_time(portfolios) == (hour + 2, 0)
        for dispatcher in (prices, portfolios):
            assert dispatcher["spec"]["scheduled_command_args"] == ["--scheduled"]
