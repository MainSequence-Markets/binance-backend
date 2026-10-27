"""ADR 0018: signal and portfolio configurations run on two workflow-declared Jobs, whose
scheduled runs two dispatcher Jobs start."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.operations import portfolio_jobs
from src.operations.portfolio_jobs import (
    PORTFOLIO_DISPATCHER_EXECUTION_PATH,
    PORTFOLIO_DISPATCHER_JOB_NAME,
    PORTFOLIO_EXECUTION_PATH,
    PORTFOLIO_JOB_NAME,
    SIGNAL_DISPATCHER_EXECUTION_PATH,
    SIGNAL_DISPATCHER_JOB_NAME,
    SIGNAL_EXECUTION_PATH,
    SIGNAL_JOB_NAME,
    WORKFLOW_PATH,
    ConfigurationJobState,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SIGNAL_JOB_UID = "99999999-9999-9999-9999-999999999999"
PORTFOLIO_JOB_UID = "88888888-8888-8888-8888-888888888888"
SIGNAL_DISPATCHER_UID = "77777777-7777-7777-7777-777777777771"
PORTFOLIO_DISPATCHER_UID = "77777777-7777-7777-7777-777777777772"
A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
C = "cccccccc-cccc-cccc-cccc-cccccccccccc"


class FakeJob:
    def __init__(
        self,
        *,
        uid: str = SIGNAL_JOB_UID,
        name: str = SIGNAL_JOB_NAME,
        execution_path: str = SIGNAL_EXECUTION_PATH,
        image_status: str = "ready",
        task_schedule: object | None = None,
        failing: set[str] | None = None,
    ) -> None:
        self.uid = uid
        self.name = name
        self.execution_path = execution_path
        self.image_status = image_status
        self.task_schedule = task_schedule
        self.failing = failing or set()
        self.cpu_request = "0.25"
        self.memory_request = "0.5"
        self.max_runtime_seconds = 3600
        self.spot = False
        self.automatic_deployment = True
        self.calls: list[list[str]] = []

    def run_job(self, *, timeout=None, command_args=None):
        if command_args[1] in self.failing:
            raise RuntimeError("Job 'x' did not start.")
        self.calls.append(list(command_args))
        return {"message": "accepted", "job_run_uid": f"run-{len(self.calls)}"}


def _dispatcher(kind: str = "signal", **overrides) -> FakeJob:
    """The kind's dispatcher Job, which holds the schedule of the kind's Job."""
    values = {
        "uid": SIGNAL_DISPATCHER_UID if kind == "signal" else PORTFOLIO_DISPATCHER_UID,
        "name": SIGNAL_DISPATCHER_JOB_NAME if kind == "signal" else PORTFOLIO_DISPATCHER_JOB_NAME,
        "execution_path": (
            SIGNAL_DISPATCHER_EXECUTION_PATH
            if kind == "signal"
            else PORTFOLIO_DISPATCHER_EXECUTION_PATH
        ),
        **overrides,
    }
    return FakeJob(**values)


def _run(
    uid,
    configuration_uid=None,
    *,
    status="SUCCEEDED",
    job_uid=SIGNAL_JOB_UID,
    job_name=SIGNAL_JOB_NAME,
    command_args=None,
):
    if command_args is None:
        command_args = (
            ["--configuration-uid", configuration_uid] if configuration_uid else ["--scheduled"]
        )
    return SimpleNamespace(
        uid=uid,
        job_uid=job_uid,
        job_name=job_name,
        status=status,
        command_args=command_args,
        execution_start=None,
        execution_end=None,
        commit_hash="abc123",
        runtime_image_uid=None,
        runtime_image_digest=None,
        observability=None,
    )


@pytest.fixture
def platform(monkeypatch):
    """Fake `Job` and `JobRun` clients: `jobs` by name, `runs` newest first."""

    state = SimpleNamespace(jobs=[], runs=[], job_queries=[], scanned=0)

    class Job:
        @classmethod
        def filter(cls, **kwargs):
            state.job_queries.append(kwargs)
            return [job for job in state.jobs if job.name == kwargs["name"]]

    class JobRun:
        @classmethod
        def iter_filter(cls, *, job__uid, max_items, timeout):
            assert max_items == portfolio_jobs.RUN_SCAN_LIMIT
            for run in state.runs:
                if run.job_uid == job__uid:
                    state.scanned += 1
                    yield run

        @classmethod
        def filter(cls, *, uid, timeout):
            return [run for run in state.runs if run.uid == uid]

    monkeypatch.setattr("mainsequence.client.Job", Job)
    monkeypatch.setattr("mainsequence.client.JobRun", JobRun)
    return state


def _configuration(monkeypatch, *, kind="signal", uid=A):
    configuration = SimpleNamespace(uid=uuid.UUID(uid))
    getter = "get_signal_configuration" if kind == "signal" else "get_portfolio_configuration"
    monkeypatch.setattr(portfolio_jobs, getter, lambda value: configuration)
    return configuration


def _preflight(monkeypatch, blocked: dict[str, list[str]] | None = None):
    blocked = blocked or {}

    def preflight(configuration_uid):
        blockers = blocked.get(str(configuration_uid), [])
        return SimpleNamespace(allowed=not blockers, blockers=blockers)

    monkeypatch.setattr("src.portfolios.execution.preflight_portfolio_configuration", preflight)


def test_the_declared_job_is_found_by_name_and_reviewed_launcher(platform) -> None:
    assert portfolio_jobs.resolve_configuration_job("signal") is None
    assert platform.job_queries == [{"name": SIGNAL_JOB_NAME, "timeout": 60}]

    job = FakeJob()
    platform.jobs = [job]
    assert portfolio_jobs.resolve_configuration_job("signal") is job

    platform.jobs = [FakeJob(execution_path="src/jobs/other.py")]
    with pytest.raises(RuntimeError, match="does not run"):
        portfolio_jobs.resolve_configuration_job("signal")

    platform.jobs = [FakeJob(), FakeJob()]
    with pytest.raises(RuntimeError, match="More than one branch Job"):
        portfolio_jobs.resolve_configuration_job("signal")


def test_launch_starts_one_run_that_carries_the_configuration_uid(platform, monkeypatch) -> None:
    job = FakeJob()
    platform.jobs = [job]
    platform.runs = [_run("other", B, status="RUNNING")]
    _configuration(monkeypatch)

    submission = portfolio_jobs.launch_signal_job(A)

    assert job.calls == [["--configuration-uid", A]]
    assert submission == portfolio_jobs.JobSubmission(A, SIGNAL_JOB_UID, "run-1", "QUEUED")


def test_launch_refuses_without_a_ready_job_or_while_a_run_is_active(platform, monkeypatch) -> None:
    _configuration(monkeypatch)
    with pytest.raises(ValueError, match=WORKFLOW_PATH):
        portfolio_jobs.launch_signal_job(A)

    platform.jobs = [FakeJob(image_status="building")]
    with pytest.raises(ValueError, match="image is not ready"):
        portfolio_jobs.launch_signal_job(A)

    job = FakeJob()
    platform.jobs = [job]
    platform.runs = [_run("newest", A, status="RUNNING"), _run("older", A)]
    with pytest.raises(ValueError, match="pending or running"):
        portfolio_jobs.launch_signal_job(A)
    assert job.calls == []


def test_portfolio_launch_requires_an_allowed_preflight(platform, monkeypatch) -> None:
    job = FakeJob(
        uid=PORTFOLIO_JOB_UID, name=PORTFOLIO_JOB_NAME, execution_path=PORTFOLIO_EXECUTION_PATH
    )
    platform.jobs = [job]
    _configuration(monkeypatch, kind="portfolio")
    _preflight(monkeypatch, {A: ["bars are missing"]})
    with pytest.raises(ValueError, match="Portfolio preflight is blocked: bars are missing"):
        portfolio_jobs.launch_portfolio_job(A)
    assert job.calls == []

    _preflight(monkeypatch)
    assert portfolio_jobs.launch_portfolio_job(A).job_uid == PORTFOLIO_JOB_UID
    assert job.calls == [["--configuration-uid", A]]


def test_runs_map_back_to_configurations_through_their_arguments(platform) -> None:
    platform.jobs = [FakeJob()]
    platform.runs = [
        _run("a-new", A, status="RUNNING"),
        _run("dispatch"),
        _run("b", B, status="COMPLETED"),
        _run("a-old", A, status="ERROR"),
        _run("bars", A, job_uid="other-job", job_name="Binance Bars Update"),
    ]

    runs = portfolio_jobs.list_configuration_runs(SimpleNamespace(uid=A), kind="signal")
    assert [run.uid for run in runs] == ["a-new", "a-old"]
    assert runs[0].configuration_uid == A
    assert runs[0].command_args == ["--configuration-uid", A]
    assert runs[1].status == "FAILED"
    assert runs[1].failure_message == "The failed JobRun did not complete."
    limited = portfolio_jobs.list_configuration_runs(SimpleNamespace(uid=A), kind="signal", limit=1)
    assert [run.uid for run in limited] == ["a-new"]

    platform.scanned = 0
    state = portfolio_jobs.configuration_job_state("signal", [A, uuid.UUID(B)])
    assert state.job is platform.jobs[0]
    assert {key: run.uid for key, run in state.latest_runs.items()} == {A: "a-new", B: "b"}
    assert state.latest_runs[B].status == "SUCCEEDED"
    assert platform.scanned == 3


def test_configuration_state_before_the_push_has_no_job_and_no_runs(platform) -> None:
    state = portfolio_jobs.configuration_job_state("portfolio", [A])
    assert state == ConfigurationJobState(job=None, latest_runs={}, dispatcher=None)
    assert portfolio_jobs.list_configuration_runs(SimpleNamespace(uid=A), kind="portfolio") == []


def test_configuration_state_names_the_dispatcher_that_schedules_the_job(platform) -> None:
    job = FakeJob(
        uid=PORTFOLIO_JOB_UID, name=PORTFOLIO_JOB_NAME, execution_path=PORTFOLIO_EXECUTION_PATH
    )
    dispatcher = _dispatcher("portfolio")
    platform.jobs = [job, dispatcher, _dispatcher("signal")]

    state = portfolio_jobs.configuration_job_state("portfolio", [A])

    assert (state.job, state.dispatcher) == (job, dispatcher)
    assert portfolio_jobs.resolve_dispatcher_job("portfolio") is dispatcher
    assert {"name": PORTFOLIO_DISPATCHER_JOB_NAME, "timeout": 60} in platform.job_queries

    platform.jobs = [job, _dispatcher("portfolio", execution_path="src/jobs/other.py")]
    with pytest.raises(RuntimeError, match="does not run"):
        portfolio_jobs.resolve_dispatcher_job("portfolio")


def test_job_run_lookup_owns_only_runs_of_this_branch_jobs(platform) -> None:
    mine, dispatch, bars, other_branch, missing = (
        f"{index}{index}{index}{index}0000-0000-0000-0000-000000000000" for index in range(1, 6)
    )
    dispatcher_run = "66660000-0000-0000-0000-000000000000"
    platform.jobs = [FakeJob(), _dispatcher()]
    platform.runs = [
        _run(mine, A),
        _run(dispatch),
        _run(bars, job_uid="bars-job", job_name="Binance Bars Update"),
        _run(other_branch, A, job_uid="77777777-7777-7777-7777-777777777777"),
        _run(
            dispatcher_run,
            job_uid=SIGNAL_DISPATCHER_UID,
            job_name=SIGNAL_DISPATCHER_JOB_NAME,
        ),
    ]

    run = portfolio_jobs.get_configuration_job_run(mine)
    assert (run.configuration_uid, run.job_uid) == (A, SIGNAL_JOB_UID)
    assert run.command_args == ["--configuration-uid", A]
    assert portfolio_jobs.get_configuration_job_run(dispatch).configuration_uid is None
    assert portfolio_jobs.get_configuration_job_run(bars) is None
    assert portfolio_jobs.get_configuration_job_run(other_branch) is None
    assert portfolio_jobs.get_configuration_job_run(missing) is None
    # A dispatcher's scheduled run belongs to no configuration and is not a configuration run.
    assert portfolio_jobs.get_configuration_job_run(dispatcher_run) is None


def test_scheduled_run_starts_one_run_per_scheduled_configuration(platform, monkeypatch) -> None:
    job = FakeJob(failing={C})
    platform.jobs = [job]
    platform.runs = [_run("b-running", B, status="QUEUED"), _run("a-done", A)]
    monkeypatch.setattr(
        portfolio_jobs,
        "scheduled_signal_configurations",
        lambda: [SimpleNamespace(uid=uuid.UUID(value)) for value in (A, B, C)],
    )

    summary = portfolio_jobs.dispatch_scheduled_configurations("signal")

    assert job.calls == [["--configuration-uid", A]]
    assert summary["job_uid"] == SIGNAL_JOB_UID
    assert summary["scheduled_configurations"] == 3
    assert summary["launched"] == [{"configuration_uid": A, "job_run_uid": "run-1"}]
    assert summary["skipped"] == [{"configuration_uid": B, "reason": "pending or running JobRun"}]
    assert [item["configuration_uid"] for item in summary["failed"]] == [C]


def test_scheduled_portfolio_run_skips_a_blocked_preflight(platform, monkeypatch) -> None:
    job = FakeJob(
        uid=PORTFOLIO_JOB_UID, name=PORTFOLIO_JOB_NAME, execution_path=PORTFOLIO_EXECUTION_PATH
    )
    platform.jobs = [job]
    monkeypatch.setattr(
        portfolio_jobs,
        "scheduled_portfolio_configurations",
        lambda: [SimpleNamespace(uid=uuid.UUID(value)) for value in (A, B)],
    )
    _preflight(monkeypatch, {B: ["signal is stale"]})

    summary = portfolio_jobs.dispatch_scheduled_configurations("portfolio")

    assert job.calls == [["--configuration-uid", A]]
    assert summary["skipped"] == [
        {"configuration_uid": B, "reason": "Portfolio preflight is blocked: signal is stale"}
    ]
    assert summary["failed"] == []


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--scheduled"],
        ["--configuration-uid", A, "--scheduled"],
        ["--configuration-uid", "not-a-uid"],
        ["--universe-uid", A],
    ],
)
def test_job_entry_points_run_exactly_one_configuration(argv) -> None:
    # The scheduled run belongs to the dispatcher: a Job cannot declare `runner` on itself.
    for kind in ("signal", "portfolio"):
        with pytest.raises(SystemExit):
            portfolio_jobs.build_job_argument_parser(kind).parse_args(argv)
        parsed = portfolio_jobs.build_job_argument_parser(kind).parse_args(
            ["--configuration-uid", A.upper()]
        )
        assert parsed.configuration_uid == A


@pytest.mark.parametrize(
    "argv",
    [[], ["--configuration-uid", A], ["--scheduled", "--configuration-uid", A]],
)
def test_dispatcher_entry_points_take_only_the_scheduled_argument(argv) -> None:
    for kind in ("signal", "portfolio"):
        with pytest.raises(SystemExit):
            portfolio_jobs.build_dispatcher_argument_parser(kind).parse_args(argv)
        assert (
            portfolio_jobs.build_dispatcher_argument_parser(kind)
            .parse_args(["--scheduled"])
            .scheduled
        )


def test_dispatcher_job_starts_the_scheduled_runs_of_its_kind(monkeypatch) -> None:
    dispatched = []
    monkeypatch.setattr(
        portfolio_jobs,
        "dispatch_scheduled_configurations",
        lambda kind: dispatched.append(kind) or {"kind": kind, "failed": []},
    )

    assert portfolio_jobs.run_dispatcher_job("portfolio", ["--scheduled"])["kind"] == "portfolio"
    assert dispatched == ["portfolio"]
    with pytest.raises(SystemExit):
        portfolio_jobs.run_configuration_job("signal", ["--scheduled"])
    assert dispatched == ["portfolio"]


def test_signal_entry_point_executes_the_selected_configuration(monkeypatch, capsys) -> None:
    from src.jobs.run_binance_market_cap_signal import main

    executed = []
    monkeypatch.setenv("JOB_RUN_UID", "run-uid")
    monkeypatch.setattr(
        "src.portfolios.signal_execution.execute_signal_configuration",
        lambda uid: executed.append(uid) or SimpleNamespace(summary=lambda: {"rows": 3}),
    )

    assert main(["--configuration-uid", A.upper()]) == 0
    assert executed == [A]
    assert json.loads(capsys.readouterr().out) == {
        "configuration_uid": A,
        "job_run_uid": "run-uid",
        "rows": 3,
    }


@pytest.mark.parametrize(
    ("launcher", "kind"),
    [
        ("dispatch_binance_market_cap_signal", "signal"),
        ("dispatch_binance_market_cap_portfolio", "portfolio"),
    ],
)
def test_dispatcher_entry_point_fails_only_when_a_start_fails(
    monkeypatch, capsys, launcher, kind
) -> None:
    import importlib

    main = importlib.import_module(f"src.jobs.{launcher}").main
    failed: list[dict[str, int]] = []
    monkeypatch.setattr(
        portfolio_jobs,
        "dispatch_scheduled_configurations",
        lambda kind: {"kind": kind, "launched": [], "skipped": [], "failed": list(failed)},
    )

    assert main(["--scheduled"]) == 0
    assert json.loads(capsys.readouterr().out)["kind"] == kind

    failed.append({"x": 1})
    assert main(["--scheduled"]) == 1
    assert json.loads(capsys.readouterr().out)["kind"] == kind

    with pytest.raises(SystemExit):
        main(["--configuration-uid", A])


def test_pause_and_resume_toggle_the_scheduled_flag(monkeypatch) -> None:
    configuration = _configuration(monkeypatch)
    updates = []
    monkeypatch.setattr(
        portfolio_jobs,
        "update_signal_configuration",
        lambda uid, **values: updates.append((uid, values)) or configuration,
    )

    portfolio_jobs.pause_signal_job(A)
    portfolio_jobs.resume_signal_job(A)

    assert updates == [
        (configuration.uid, {"scheduled": False}),
        (configuration.uid, {"scheduled": True}),
    ]


def test_signal_responses_report_the_declared_job_and_lifecycle(monkeypatch) -> None:
    from api.app.services import portfolio_resources

    class Row(SimpleNamespace):
        def model_dump(self, mode="json"):
            return {"uid": str(self.uid), "name": self.name, "scheduled": self.scheduled}

    # The Job has no schedule of its own; its dispatcher's schedule is the one reported.
    job = FakeJob()
    dispatcher = _dispatcher(
        task_schedule={
            "schedule": {"type": "crontab", "expression": "30 0 * * *", "timezone": "UTC"}
        }
    )
    run = portfolio_jobs._shape_run(_run("a-run", A, status="RUNNING"))
    rows = [Row(uid=A, name="a", scheduled=True), Row(uid=B, name="b", scheduled=False)]
    states = {
        "signal": ConfigurationJobState(job=job, latest_runs={A: run}, dispatcher=dispatcher)
    }
    monkeypatch.setattr(
        portfolio_resources,
        "configuration_job_state",
        lambda kind, uids: states.get(kind, ConfigurationJobState(job=None, latest_runs={})),
    )
    monkeypatch.setattr(
        portfolio_resources,
        "build_universe_market_cap_signal",
        lambda row: SimpleNamespace(signal_uid=f"signal-{row.name}"),
    )

    first, second = portfolio_resources._signal_responses(rows)

    assert (first["job_uid"], second["job_uid"]) == (SIGNAL_JOB_UID, SIGNAL_JOB_UID)
    assert first["job"]["uid"] == SIGNAL_JOB_UID
    assert first["job"]["schedule_expression"] == "30 0 * * *"
    assert first["job"]["schedule_timezone"] == "UTC"
    assert (first["lifecycle_state"], second["lifecycle_state"]) == ("ready", "paused")
    assert (first["latest_run_status"], second["latest_run_status"]) == ("RUNNING", None)

    # Without a dispatcher nothing schedules the Job, so a scheduled configuration is paused.
    states["signal"] = ConfigurationJobState(job=job, latest_runs={})
    (unscheduled,) = portfolio_resources._signal_responses(rows[:1])
    assert unscheduled["job_uid"] == SIGNAL_JOB_UID
    assert unscheduled["job"]["schedule_expression"] is None
    assert unscheduled["lifecycle_state"] == "paused"

    states.clear()
    (provisioning,) = portfolio_resources._signal_responses(rows[:1])
    assert (provisioning["job_uid"], provisioning["job"]) == (None, None)
    assert provisioning["lifecycle_state"] == "provisioning"


def test_portfolio_responses_report_the_job_with_its_dispatchers_schedule(monkeypatch) -> None:
    from api.app.services import portfolio_resources

    class Row(SimpleNamespace):
        def model_dump(self, mode="json"):
            return {"uid": str(self.uid), "scheduled": True}

    job = FakeJob(
        uid=PORTFOLIO_JOB_UID, name=PORTFOLIO_JOB_NAME, execution_path=PORTFOLIO_EXECUTION_PATH
    )
    dispatcher = _dispatcher(
        "portfolio", task_schedule={"schedule": {"type": "crontab", "expression": "0 2 * * *"}}
    )
    row = Row(
        uid=A,
        signal_configuration_uid=B,
        rebalance_configuration_uid=C,
        exposure_type="spot_currency",
    )
    monkeypatch.setattr(
        portfolio_resources,
        "configuration_job_state",
        lambda kind, uids: ConfigurationJobState(job=job, latest_runs={}, dispatcher=dispatcher),
    )
    monkeypatch.setattr(
        portfolio_resources,
        "signal_configurations_by_uids",
        lambda uids: {B: SimpleNamespace(uid=B, derived_universe_uid=None)},
    )
    monkeypatch.setattr(
        portfolio_resources,
        "rebalance_configurations_by_uids",
        lambda uids: {C: SimpleNamespace(strategy="calendar")},
    )
    monkeypatch.setattr(
        portfolio_resources,
        "build_universe_market_cap_signal",
        lambda row: SimpleNamespace(signal_uid="signal-b"),
    )

    (response,) = portfolio_resources._portfolio_responses([row])

    assert response["job_uid"] == PORTFOLIO_JOB_UID
    assert response["job"]["uid"] == PORTFOLIO_JOB_UID
    assert response["job"]["schedule_expression"] == "0 2 * * *"


def test_signal_create_stores_only_the_configuration(monkeypatch) -> None:
    from api.app.portfolio_schemas import SignalJobCreateRequest
    from api.app.services import portfolio_resources

    created = []
    monkeypatch.setattr(
        portfolio_resources,
        "create_signal_configuration",
        lambda **values: created.append(values) or "row",
    )
    monkeypatch.setattr(portfolio_resources, "_signal_responses", lambda rows: rows)

    request = SignalJobCreateRequest(name="Top 10", derived_universe_uid=A, scheduled=False)
    assert portfolio_resources.create_signal(request) == "row"
    assert created == [
        {
            "name": "Top 10",
            "description": None,
            "derived_universe_uid": A,
            "weighting_method": "market_cap",
            "maximum_forward_fill_seconds": 172_800,
            "scheduled": False,
        }
    ]


def test_job_run_status_returns_the_run_arguments(monkeypatch) -> None:
    from api.app.services import operations

    shaped = portfolio_jobs._shape_run(_run("run-uid", A, status="ERROR"))
    monkeypatch.setattr(operations, "get_configuration_job_run", lambda uid: shaped)

    response = operations.get_job_run("run-uid")

    assert response.configuration_uid == A
    assert response.command_args == ["--configuration-uid", A]
    assert response.error.code == "job_run_failed"


def test_configurations_store_the_scheduled_flag_but_no_job_link() -> None:
    from src.portfolios.configurations import (
        BinanceMarketCapPortfolioConfiguration,
        BinanceMarketCapPortfolioConfigurationTable,
        BinanceMarketCapSignalConfiguration,
        BinanceMarketCapSignalConfigurationTable,
    )

    for table in (
        BinanceMarketCapSignalConfigurationTable,
        BinanceMarketCapPortfolioConfigurationTable,
    ):
        column = table.__table__.columns["scheduled"]
        assert column.nullable is False
        assert column.default.arg is True
    for row_type in (BinanceMarketCapSignalConfiguration, BinanceMarketCapPortfolioConfiguration):
        assert "scheduled" in row_type.model_fields
        assert "job_uid" not in row_type.model_fields

    revision = PROJECT_ROOT.joinpath(
        "src/migrations/versions/binance_connectors/0017_adr_0018_scheduled_configurations.py"
    ).read_text()
    assert 'down_revision: Union[str, Sequence[str], None] = "0016"' in revision
    assert '"binance_connectors__market_cap_signal_configuration"' in revision
    assert '"binance_connectors__market_cap_portfolio_configuration"' in revision
    assert "server_default=sa.true()" in revision


def test_no_code_creates_or_schedules_jobs_through_the_api() -> None:
    sources = [
        path.read_text()
        for root in ("src", "api")
        for path in PROJECT_ROOT.joinpath(root).rglob("*.py")
    ]
    for source in sources:
        assert "Job.create(" not in source
        assert "create_schedule" not in source
