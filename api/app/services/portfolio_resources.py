"""HTTP shaping for ADR 0013 signal, rebalance, portfolio, and Job resources."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict
from typing import Any, Mapping

from src.operations.portfolio_jobs import (
    create_portfolio_job,
    create_signal_job,
    delete_portfolio_job,
    delete_signal_job,
    launch_portfolio_job,
    launch_signal_job,
    list_configuration_runs,
    normalize_job_settings,
    pause_signal_job,
    provision_configuration_job,
    reconcile_signal_job,
    resume_signal_job,
)
from src.portfolios.configurations import (
    create_rebalance_configuration,
    get_portfolio_configuration,
    get_rebalance_configuration,
    get_signal_configuration,
    list_portfolio_configurations,
    list_rebalance_configurations,
    list_signal_configurations,
    rebalance_configurations_by_uids,
    signal_configurations_by_uids,
    update_portfolio_configuration,
    update_rebalance_configuration,
    update_signal_configuration,
)
from src.portfolios.execution import preflight_portfolio_configuration
from src.portfolios.signal_history import read_signal_observation_matrix
from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

from ..portfolio_schemas import (
    JobSettingsRequest,
    PortfolioCreateRequest,
    PortfolioUpdateRequest,
    RebalanceCreateRequest,
    RebalanceUpdateRequest,
    SignalJobCreateRequest,
    SignalJobUpdateRequest,
)
from .common import collection_response, json_safe


def _value(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _schedule_payload(job: Any) -> dict[str, Any]:
    task_schedule = getattr(job, "task_schedule", None)
    schedule = _value(task_schedule, "schedule") if task_schedule is not None else None
    if schedule is None:
        return {
            "schedule_type": None,
            "schedule_every": None,
            "schedule_period": None,
            "schedule_expression": None,
            "schedule_timezone": None,
            "schedule_start_time": None,
        }
    kind = str(_value(schedule, "type", _value(schedule, "schedule_type", ""))).lower()
    if kind == "interval":
        return {
            "schedule_type": "interval",
            "schedule_every": _value(schedule, "every"),
            "schedule_period": _value(schedule, "period"),
            "schedule_expression": None,
            "schedule_timezone": None,
            "schedule_start_time": _value(schedule, "start_time"),
        }
    expression = _value(schedule, "expression") or " ".join(
        str(_value(schedule, key, "*"))
        for key in ("minute", "hour", "day_of_month", "month_of_year", "day_of_week")
    )
    return {
        "schedule_type": "crontab",
        "schedule_every": None,
        "schedule_period": None,
        "schedule_expression": expression,
        "schedule_timezone": _value(schedule, "timezone"),
        "schedule_start_time": _value(schedule, "start_time"),
    }


def _job_by_uid(job_uid: Any) -> Any | None:
    if job_uid is None:
        return None
    from mainsequence.client import Job

    rows = list(Job.filter(uid=str(job_uid), timeout=60))
    if len(rows) > 1:
        raise RuntimeError(f"Job {job_uid!s} resolved more than once.")
    return rows[0] if rows else None


def _job_payload(job: Any | None) -> dict[str, Any] | None:
    if job is None:
        return None
    image_status = getattr(job, "image_status", None)
    image_status = getattr(image_status, "value", image_status)
    return {
        "uid": str(job.uid),
        **_schedule_payload(job),
        "cpu_request": str(job.cpu_request) if job.cpu_request is not None else None,
        "memory_request": str(job.memory_request) if job.memory_request is not None else None,
        "max_runtime_seconds": job.max_runtime_seconds,
        "spot": bool(job.spot),
        "image_status": str(image_status) if image_status is not None else None,
        "automatic_deployment": bool(job.automatic_deployment),
    }


def _runtime_maps(rows: list[Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    from mainsequence.client import Job, JobRun

    job_uids = list(dict.fromkeys(str(row.job_uid) for row in rows if row.job_uid is not None))
    if not job_uids:
        return {}, {}
    jobs = list(Job.filter(uid__in=job_uids, timeout=60))
    runs = list(JobRun.filter(job__uid__in=job_uids, timeout=60))
    jobs_by_uid = {str(job.uid): job for job in jobs}
    latest: dict[str, Any] = {}
    minimum = dt.datetime.min.replace(tzinfo=dt.UTC)
    for run in runs:
        key = str(run.job_uid or "")
        current = latest.get(key)
        if current is None or (run.execution_start or minimum) > (
            current.execution_start or minimum
        ):
            latest[key] = run
    return jobs_by_uid, latest


def _status(value: Any) -> str:
    raw = getattr(value, "value", value)
    status = str(raw or "").upper()
    return {
        "COMPLETE": "SUCCEEDED",
        "COMPLETED": "SUCCEEDED",
        "SUCCESS": "SUCCEEDED",
        "ERROR": "FAILED",
    }.get(status, status)


def _signal_responses(rows: list[Any]) -> list[dict[str, Any]]:
    jobs, latest = _runtime_maps(rows)
    result = []
    for row in rows:
        job = jobs.get(str(row.job_uid))
        run = latest.get(str(row.job_uid))
        signal_uid = build_universe_market_cap_signal(row).signal_uid
        result.append(
            json_safe(
                {
                    **row.model_dump(mode="json"),
                    "signal_uid": signal_uid,
                    "job": _job_payload(job),
                    "lifecycle_state": (
                        "provisioning"
                        if job is None
                        else ("ready" if getattr(job, "task_schedule", None) else "paused")
                    ),
                    "latest_run_status": _status(run.status) if run is not None else None,
                    "latest_run_at": run.execution_start if run is not None else None,
                }
            )
        )
    return result


def list_signals(*, limit: int, offset: int, search: str | None, ordering: str):
    rows, total = list_signal_configurations(
        limit=limit, offset=offset, search=search, ordering=ordering
    )
    return collection_response(
        items=_signal_responses(rows), total=total, limit=limit, offset=offset
    )


def get_signal(configuration_uid: str) -> dict[str, Any] | None:
    row = get_signal_configuration(configuration_uid)
    return _signal_responses([row])[0] if row is not None else None


def _settings(request: JobSettingsRequest):
    return normalize_job_settings(**request.model_dump())


def create_signal(request: SignalJobCreateRequest) -> dict[str, Any]:
    payload = request.model_dump()
    settings = normalize_job_settings(**payload.pop("job"))
    return _signal_responses([create_signal_job(job_settings=settings, **payload)])[0]


def update_signal(configuration_uid: str, request: SignalJobUpdateRequest) -> dict[str, Any]:
    payload = request.model_dump(exclude_unset=True)
    job_payload = payload.pop("job", None)
    row = update_signal_configuration(configuration_uid, **payload)
    if job_payload is not None:
        provision_configuration_job(
            row, kind="signal", settings=normalize_job_settings(**job_payload)
        )
        row = get_signal_configuration(configuration_uid)
    return _signal_responses([row])[0]


def delete_signal(configuration_uid: str) -> dict[str, Any]:
    return delete_signal_job(configuration_uid)


def signal_action(configuration_uid: str, action: str, job: JobSettingsRequest | None = None):
    if action == "run":
        submission = asdict(launch_signal_job(configuration_uid))
        return {
            **submission,
            "status_url": "/v1/operations/job-runs/{}".format(submission["job_run_uid"]),
            "poll_after_ms": 1000,
        }
    if action == "pause":
        pause_signal_job(configuration_uid)
    elif action == "resume":
        if job is None:
            raise ValueError("Resume requires Job settings because paused schedules are detached.")
        resume_signal_job(configuration_uid, settings=_settings(job))
    elif action == "reconcile":
        reconcile_signal_job(
            configuration_uid,
            settings=_settings(job) if job is not None else None,
        )
    else:
        raise ValueError(f"Unsupported signal action {action!r}.")
    return get_signal(configuration_uid)


def signal_runs(configuration_uid: str, *, limit: int) -> list[dict[str, Any]]:
    row = get_signal_configuration(configuration_uid)
    if row is None:
        raise LookupError(f"Signal configuration {configuration_uid} does not exist.")
    return [json_safe(asdict(run)) for run in list_configuration_runs(row, limit=limit)]


def signal_observations(configuration_uid: str, *, limit: int) -> dict[str, Any]:
    row = get_signal_configuration(configuration_uid)
    if row is None:
        raise LookupError(f"Signal configuration {configuration_uid} does not exist.")
    signal_uid = build_universe_market_cap_signal(row).signal_uid
    matrix = read_signal_observation_matrix(signal_uid=signal_uid, observation_limit=limit)
    summary = matrix.summary()
    return {
        "configuration_uid": str(row.uid),
        **summary,
        "observation_count": len(matrix.time_indexes),
        "asset_count": len(matrix.assets),
    }


def list_rebalances(*, limit: int, offset: int, search: str | None, ordering: str):
    rows, total = list_rebalance_configurations(
        limit=limit, offset=offset, search=search, ordering=ordering
    )
    return collection_response(
        items=[json_safe(row.model_dump(mode="json")) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def create_rebalance(request: RebalanceCreateRequest) -> dict[str, Any]:
    return json_safe(create_rebalance_configuration(**request.model_dump()).model_dump(mode="json"))


def get_rebalance(configuration_uid: str) -> dict[str, Any] | None:
    row = get_rebalance_configuration(configuration_uid)
    return json_safe(row.model_dump(mode="json")) if row is not None else None


def update_rebalance(configuration_uid: str, request: RebalanceUpdateRequest) -> dict[str, Any]:
    row = update_rebalance_configuration(
        configuration_uid, **request.model_dump(exclude_unset=True)
    )
    return json_safe(row.model_dump(mode="json"))


def delete_rebalance(configuration_uid: str) -> dict[str, Any]:
    from src.portfolios.configurations import delete_rebalance_configuration

    return delete_rebalance_configuration(configuration_uid)


def _portfolio_responses(rows: list[Any]) -> list[dict[str, Any]]:
    if not rows:
        return []
    jobs, latest = _runtime_maps(rows)
    signal_rows = signal_configurations_by_uids([row.signal_configuration_uid for row in rows])
    rebalance_rows = rebalance_configurations_by_uids(
        [row.rebalance_configuration_uid for row in rows]
    )
    result = []
    for row in rows:
        signal = signal_rows.get(str(row.signal_configuration_uid))
        rebalance = rebalance_rows.get(str(row.rebalance_configuration_uid))
        if signal is None or rebalance is None:
            raise RuntimeError(f"Portfolio configuration {row.uid} has unresolved relationships.")
        job = jobs.get(str(row.job_uid))
        run = latest.get(str(row.job_uid))
        source_signal_uid = build_universe_market_cap_signal(signal).signal_uid
        result.append(
            json_safe(
                {
                    **row.model_dump(mode="json"),
                    "signal_uid": source_signal_uid,
                    "source_signal_uid": source_signal_uid,
                    "portfolio_signal_uid": (
                        source_signal_uid
                        if row.exposure_type == "spot_currency"
                        or signal.derived_universe_uid is not None
                        else None
                    ),
                    "funding_dataset_identifier": (
                        "BinancePerpetualFundingRateTS"
                        if row.exposure_type == "usdm_perpetual"
                        else None
                    ),
                    "rebalance_strategy": rebalance.strategy,
                    "job": _job_payload(job),
                    "latest_run_status": _status(run.status) if run is not None else None,
                    "latest_run_at": run.execution_start if run is not None else None,
                }
            )
        )
    return result


def list_portfolios(*, limit: int, offset: int, search: str | None, ordering: str):
    rows, total = list_portfolio_configurations(
        limit=limit, offset=offset, search=search, ordering=ordering
    )
    return collection_response(
        items=_portfolio_responses(rows), total=total, limit=limit, offset=offset
    )


def get_portfolio(configuration_uid: str) -> dict[str, Any] | None:
    row = get_portfolio_configuration(configuration_uid)
    return _portfolio_responses([row])[0] if row is not None else None


def create_portfolio(request: PortfolioCreateRequest) -> dict[str, Any]:
    payload = request.model_dump()
    settings = normalize_job_settings(**payload.pop("job"))
    return _portfolio_responses([create_portfolio_job(job_settings=settings, **payload)])[0]


def update_portfolio(configuration_uid: str, request: PortfolioUpdateRequest) -> dict[str, Any]:
    payload = request.model_dump(exclude_unset=True)
    job_payload = payload.pop("job", None)
    row = update_portfolio_configuration(configuration_uid, **payload)
    if job_payload is not None:
        provision_configuration_job(
            row, kind="portfolio", settings=normalize_job_settings(**job_payload)
        )
        row = get_portfolio_configuration(configuration_uid)
    return _portfolio_responses([row])[0]


def delete_portfolio(configuration_uid: str) -> dict[str, Any]:
    return delete_portfolio_job(configuration_uid)


def portfolio_capabilities() -> dict[str, Any]:
    from src.portfolios.execution import (
        binance_position_aware_portfolio_job_available,
        coordinated_execution_simulation_available,
    )

    upstream_available = coordinated_execution_simulation_available()
    futures_available = upstream_available and binance_position_aware_portfolio_job_available()
    return {
        "portfolio_exposure_is_inferred": True,
        "derived_universe_target_types": [
            {
                "value": "base_currency",
                "label": "Base currency",
                "availability": "available",
                "requires_initial_nav": False,
                "held_asset_type": "currency",
                "funding_enabled": False,
            },
            {
                "value": "usdm_perpetual",
                "label": "USD-M perpetual",
                "availability": "available" if futures_available else "blocked",
                "requires_initial_nav": True,
                "held_asset_type": "future",
                "funding_enabled": True,
                "funding_dataset_identifier": "BinancePerpetualFundingRateTS",
                "upstream_execution_simulation_available": upstream_available,
                "blocker": (
                    None
                    if futures_available
                    else (
                        "ms-markets coordinated target-weight execution simulation "
                        "is installed, but the Binance PortfolioEngine Job composition "
                        "is not yet implemented."
                        if upstream_available
                        else (
                            "The installed ms-markets release does not provide coordinated "
                            "target-weight execution simulation with signed quantities."
                        )
                    )
                ),
            },
        ],
        "user_supplied_time_index_meta_table_uids": False,
    }


def portfolio_preflight(configuration_uid: str) -> dict[str, Any]:
    return preflight_portfolio_configuration(configuration_uid).summary()


def portfolio_run(configuration_uid: str) -> dict[str, Any]:
    preflight = preflight_portfolio_configuration(configuration_uid)
    if not preflight.allowed:
        raise ValueError("Portfolio preflight is blocked: " + "; ".join(preflight.blockers))
    submission = asdict(launch_portfolio_job(configuration_uid))
    return {
        **submission,
        "status_url": "/v1/operations/job-runs/{}".format(submission["job_run_uid"]),
        "poll_after_ms": 1000,
    }


def portfolio_runs(configuration_uid: str, *, limit: int) -> list[dict[str, Any]]:
    row = get_portfolio_configuration(configuration_uid)
    if row is None:
        raise LookupError(f"Portfolio configuration {configuration_uid} does not exist.")
    return [json_safe(asdict(run)) for run in list_configuration_runs(row, limit=limit)]


def _projection_records(frame: Any, *, limit: int | None = None) -> list[dict[str, Any]]:
    if frame is None or frame.empty:
        return []
    flat = frame.copy().reset_index()
    if limit is not None:
        flat = flat.tail(limit)
    flat = flat.astype(object).where(flat.notna(), None)
    return json_safe(flat.to_dict(orient="records"))


def portfolio_accounting_results(
    configuration_uid: str,
    *,
    limit: int,
) -> dict[str, Any]:
    """Read canonical ledger state without exposing or persisting table UIDs."""

    import pandas as pd
    from msm_portfolios.accounting import (
        project_cash_flows,
        project_portfolio_values,
        project_state,
    )
    from msm_portfolios.data_nodes.portfolios.storage import (
        PortfolioEventLedgerStorage,
    )

    from mainsequence.meta_tables import TimeIndexTableRef
    from src.portfolios.execution import portfolio_unique_identifier

    configuration = get_portfolio_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Portfolio configuration {configuration_uid} does not exist.")
    if configuration.exposure_type != "usdm_perpetual":
        raise ValueError(
            "Ledger accounting results are available for usdm_perpetual portfolio configurations."
        )
    if configuration.initial_nav is None:
        raise RuntimeError("USD-M portfolio configuration is missing its initial NAV.")
    identifier = portfolio_unique_identifier(configuration.uid)
    ledger_ref = TimeIndexTableRef.from_uid(
        str(PortfolioEventLedgerStorage.get_time_index_meta_table().uid)
    )
    ledger = ledger_ref.get_df_between_dates(
        dimension_filters={"portfolio_identifier": [identifier]},
    )
    ledger = pd.DataFrame() if ledger is None else ledger.sort_index()
    if ledger.empty:
        return {
            "configuration_uid": str(configuration.uid),
            "portfolio_identifier": identifier,
            "valuation_asset_identifier": None,
            "ledger_event_count": 0,
            "values": [],
            "state": [],
            "cash_flows": [],
            "weights": [],
            "attribution": [],
        }

    state = project_state(ledger)
    state_flat = state.reset_index()
    latest_state = (
        state_flat.sort_values(
            ["time_index", "state_identifier"],
            kind="stable",
        )
        .groupby(
            ["portfolio_identifier", "state_identifier"],
            sort=False,
            dropna=False,
        )
        .tail(1)
        .set_index(["time_index", "portfolio_identifier", "state_identifier"])
    )
    values = project_portfolio_values(
        ledger,
        initial_nav=float(configuration.initial_nav),
    ).reset_index()
    values["nav"] = pd.to_numeric(values["close"], errors="raise") * float(
        configuration.initial_nav
    )
    values = values.set_index(["time_index", "portfolio_identifier"])

    flat = ledger.copy().reset_index()
    summaries = flat[flat["record_kind"].astype(str) == "valuation_summary"].copy()
    attribution_columns = [
        "time_index",
        "event_identifier",
        "event_type",
        "model_identifier",
        "terms_version",
        "recognized_pnl",
        "nav_before",
        "nav_after",
    ]
    attribution = summaries[attribution_columns].set_index(["time_index", "event_identifier"])

    weights: list[dict[str, Any]] = []
    progress = flat[flat["record_kind"].astype(str) == "execution_progress"].copy()
    if not progress.empty:
        latest_progress = (
            progress.sort_values(
                ["event_sequence", "record_sequence"],
                kind="stable",
            )
            .groupby("asset_identifier", sort=False, dropna=False)
            .tail(1)
        )
        for row in latest_progress.to_dict(orient="records"):
            payload = json.loads(str(row["extension_payload"]))
            weights.append(
                {
                    "time_index": row["time_index"],
                    "asset_identifier": row["asset_identifier"],
                    "target_weight": payload.get("target_weight"),
                    "weight_before": payload.get("weight_before"),
                    "weight_after": payload.get("weight_after"),
                    "remaining_weight_delta": payload.get("remaining_weight_delta"),
                    "execution_status": payload.get("execution_status"),
                }
            )

    valuation_assets = summaries["valuation_asset_identifier"].dropna().astype(str).unique()
    return {
        "configuration_uid": str(configuration.uid),
        "portfolio_identifier": identifier,
        "valuation_asset_identifier": (valuation_assets[-1] if len(valuation_assets) else None),
        "ledger_event_count": int(
            flat[["event_identifier", "event_revision"]].drop_duplicates().shape[0]
        ),
        "values": _projection_records(values, limit=limit),
        "state": _projection_records(latest_state),
        "cash_flows": _projection_records(
            project_cash_flows(ledger),
            limit=limit,
        ),
        "weights": json_safe(weights),
        "attribution": _projection_records(
            attribution,
            limit=limit,
        ),
    }


__all__ = [name for name in globals() if not name.startswith("_")]
