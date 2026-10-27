"""HTTP shaping for ADR 0013 signal, rebalance, portfolio, and Job resources.

Each configuration kind runs on one workflow-declared Job (ADR 0018). Responses report that
Job as `job_uid` and `job`: its compute and image, with the live schedule of the kind's dispatcher
Job, whose scheduled run starts the Job's scheduled runs. Both are null until a push creates the
Job on the branch, and the schedule is null while no dispatcher exists.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any, Mapping

from src.operations.portfolio_jobs import (
    configuration_job_state,
    launch_portfolio_job,
    launch_signal_job,
    list_configuration_runs,
    pause_signal_job,
    reconcile_signal_job,
    resume_signal_job,
)
from src.portfolios.configurations import (
    create_portfolio_configuration,
    create_rebalance_configuration,
    create_signal_configuration,
    delete_portfolio_configuration,
    delete_signal_configuration,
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


def _job_payload(job: Any | None, dispatcher: Any | None = None) -> dict[str, Any] | None:
    """The kind's Job, with the schedule of the dispatcher that starts its scheduled runs."""
    if job is None:
        return None
    image_status = getattr(job, "image_status", None)
    image_status = getattr(image_status, "value", image_status)
    return {
        "uid": str(job.uid),
        **_schedule_payload(dispatcher),
        "cpu_request": str(job.cpu_request) if job.cpu_request is not None else None,
        "memory_request": str(job.memory_request) if job.memory_request is not None else None,
        "max_runtime_seconds": job.max_runtime_seconds,
        "spot": bool(job.spot),
        "image_status": str(image_status) if image_status is not None else None,
        "automatic_deployment": bool(job.automatic_deployment),
    }


def _lifecycle_state(job: Any | None, row: Any, dispatcher: Any | None = None) -> str:
    """``provisioning`` before the push creates the Job, then ``ready`` or ``paused``.

    ``ready`` means the configuration is scheduled and the dispatcher that starts the Job's
    scheduled runs has a schedule.
    """
    if job is None:
        return "provisioning"
    if row.scheduled and getattr(dispatcher, "task_schedule", None):
        return "ready"
    return "paused"


def _job_fields(job: Any | None, run: Any | None, dispatcher: Any | None = None) -> dict[str, Any]:
    """The shared Job, its dispatcher's schedule and a configuration's newest run."""
    return {
        "job_uid": str(job.uid) if job is not None else None,
        "job": _job_payload(job, dispatcher),
        "latest_run_status": run.status if run is not None else None,
        "latest_run_at": run.execution_start if run is not None else None,
    }


def _signal_responses(rows: list[Any]) -> list[dict[str, Any]]:
    state = configuration_job_state("signal", [row.uid for row in rows])
    result = []
    for row in rows:
        run = state.latest_runs.get(str(row.uid))
        signal_uid = build_universe_market_cap_signal(row).signal_uid
        result.append(
            json_safe(
                {
                    **row.model_dump(mode="json"),
                    "signal_uid": signal_uid,
                    **_job_fields(state.job, run, state.dispatcher),
                    "lifecycle_state": _lifecycle_state(state.job, row, state.dispatcher),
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


def create_signal(request: SignalJobCreateRequest) -> dict[str, Any]:
    return _signal_responses([create_signal_configuration(**request.model_dump())])[0]


def update_signal(configuration_uid: str, request: SignalJobUpdateRequest) -> dict[str, Any]:
    row = update_signal_configuration(configuration_uid, **request.model_dump(exclude_unset=True))
    return _signal_responses([row])[0]


def _deleted(configuration_uid: str, storage_result: Any) -> dict[str, Any]:
    return {
        "configuration_uid": str(configuration_uid),
        "deleted": True,
        "storage_result": storage_result,
    }


def delete_signal(configuration_uid: str) -> dict[str, Any]:
    return _deleted(configuration_uid, delete_signal_configuration(configuration_uid))


def _accepted_run(submission: Any) -> dict[str, Any]:
    payload = asdict(submission)
    return {
        **payload,
        "status_url": "/v1/operations/job-runs/{}".format(payload["job_run_uid"]),
        "poll_after_ms": 1000,
    }


def signal_action(configuration_uid: str, action: str):
    if action == "run":
        return _accepted_run(launch_signal_job(configuration_uid))
    if action == "pause":
        pause_signal_job(configuration_uid)
    elif action == "resume":
        resume_signal_job(configuration_uid)
    elif action == "reconcile":
        reconcile_signal_job(configuration_uid)
    else:
        raise ValueError(f"Unsupported signal action {action!r}.")
    return get_signal(configuration_uid)


def signal_runs(configuration_uid: str, *, limit: int) -> list[dict[str, Any]]:
    row = get_signal_configuration(configuration_uid)
    if row is None:
        raise LookupError(f"Signal configuration {configuration_uid} does not exist.")
    runs = list_configuration_runs(row, kind="signal", limit=limit)
    return [json_safe(asdict(run)) for run in runs]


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
    state = configuration_job_state("portfolio", [row.uid for row in rows])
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
        run = state.latest_runs.get(str(row.uid))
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
                    **_job_fields(state.job, run, state.dispatcher),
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
    return _portfolio_responses([create_portfolio_configuration(**request.model_dump())])[0]


def update_portfolio(configuration_uid: str, request: PortfolioUpdateRequest) -> dict[str, Any]:
    row = update_portfolio_configuration(
        configuration_uid, **request.model_dump(exclude_unset=True)
    )
    return _portfolio_responses([row])[0]


def delete_portfolio(configuration_uid: str) -> dict[str, Any]:
    return _deleted(configuration_uid, delete_portfolio_configuration(configuration_uid))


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
    return _accepted_run(launch_portfolio_job(configuration_uid))


def portfolio_runs(configuration_uid: str, *, limit: int) -> list[dict[str, Any]]:
    row = get_portfolio_configuration(configuration_uid)
    if row is None:
        raise LookupError(f"Portfolio configuration {configuration_uid} does not exist.")
    runs = list_configuration_runs(row, kind="portfolio", limit=limit)
    return [json_safe(asdict(run)) for run in runs]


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

    from metatables import TimeIndexTableRef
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
    from src.portfolios.series_instances import (
        portfolio_series_tables,
        registered_time_index_meta_table,
    )

    # The ledger lives in this connector's instance (ms-markets ADR 0047).
    ledger_ref = TimeIndexTableRef.from_uid(
        str(registered_time_index_meta_table(portfolio_series_tables().event_ledger).uid)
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
