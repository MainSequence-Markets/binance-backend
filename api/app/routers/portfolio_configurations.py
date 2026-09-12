"""Durable Binance market-cap portfolio and rebalance API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from ..errors import api_http_error, not_found
from ..portfolio_schemas import (
    PortfolioCreateRequest,
    PortfolioUpdateRequest,
    RebalanceCreateRequest,
    RebalanceUpdateRequest,
)
from ..schemas import ResourceCollection, ResourceDiscoveryResponse
from ..services.common import resource_discovery, validate_ordering, validate_page_window
from ..services.portfolio_resources import (
    create_portfolio,
    create_rebalance,
    delete_portfolio,
    delete_rebalance,
    get_portfolio,
    get_rebalance,
    list_portfolios,
    list_rebalances,
    portfolio_accounting_results,
    portfolio_capabilities,
    portfolio_preflight,
    portfolio_run,
    portfolio_runs,
    update_portfolio,
    update_rebalance,
)

router = APIRouter(tags=["Portfolios"])


@router.get("/v1/portfolio-configurations", response_model=ResourceCollection)
def portfolio_configurations_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
    ordering: str = "name",
):
    validate_page_window(limit=limit, offset=offset)
    validate_ordering(ordering, allowed_fields={"name", "updated_at"})
    try:
        return list_portfolios(limit=limit, offset=offset, search=search, ordering=ordering)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/v1/portfolio-configurations/discovery", response_model=ResourceDiscoveryResponse)
def portfolio_configurations_discovery():
    return resource_discovery(
        resource_id="binance-market-cap-portfolio-configurations",
        label="Binance Market-Cap Portfolios",
        item_label="portfolio configuration",
        identity_fields=["uid"],
        searchable_fields=["name", "description"],
        orderable_fields=["name", "updated_at"],
        columns=[
            {"id": "name", "header": "Portfolio", "hideable": False},
            {"id": "exposure_type", "header": "Exposure"},
            {"id": "source_signal_uid", "header": "Source Signal UID"},
            {"id": "rebalance_strategy", "header": "Rebalance"},
            {"id": "latest_run_status", "header": "Last Run"},
            {"id": "updated_at", "header": "Updated", "data_type": "datetime"},
        ],
    )


@router.get("/v1/portfolio-configurations/capabilities", response_model=dict[str, Any])
def portfolio_configurations_capabilities():
    return portfolio_capabilities()


@router.post("/v1/portfolio-configurations", response_model=dict[str, Any], status_code=201)
def portfolio_configuration_create(request: PortfolioCreateRequest = Body(...)):
    try:
        return create_portfolio(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/v1/portfolio-configurations/{configuration_uid}", response_model=dict[str, Any])
def portfolio_configuration_get(configuration_uid: str):
    item = get_portfolio(configuration_uid)
    if item is None:
        raise not_found("Portfolio configuration not found.")
    return item


@router.patch("/v1/portfolio-configurations/{configuration_uid}", response_model=dict[str, Any])
def portfolio_configuration_update(
    configuration_uid: str, request: PortfolioUpdateRequest = Body(...)
):
    try:
        return update_portfolio(configuration_uid, request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.delete("/v1/portfolio-configurations/{configuration_uid}", response_model=dict[str, Any])
def portfolio_configuration_delete(configuration_uid: str):
    try:
        return delete_portfolio(configuration_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post(
    "/v1/portfolio-configurations/{configuration_uid}/actions/preflight",
    response_model=dict[str, Any],
)
def portfolio_configuration_preflight(configuration_uid: str):
    try:
        return portfolio_preflight(configuration_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.post(
    "/v1/portfolio-configurations/{configuration_uid}/actions/run",
    response_model=dict[str, Any],
    status_code=202,
)
def portfolio_configuration_run(configuration_uid: str):
    try:
        return portfolio_run(configuration_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get(
    "/v1/portfolio-configurations/{configuration_uid}/accounting",
    response_model=dict[str, Any],
)
def portfolio_configuration_accounting(
    configuration_uid: str,
    limit: int = Query(default=250, ge=1, le=2000),
):
    try:
        return portfolio_accounting_results(
            configuration_uid,
            limit=limit,
        )
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get(
    "/v1/portfolio-configurations/{configuration_uid}/runs",
    response_model=list[dict[str, Any]],
)
def portfolio_configuration_runs(
    configuration_uid: str, limit: int = Query(default=25, ge=1, le=100)
):
    try:
        return portfolio_runs(configuration_uid, limit=limit)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get("/v1/portfolio-rebalance-configurations", response_model=ResourceCollection)
def rebalance_configurations_list(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = None,
    ordering: str = "name",
):
    validate_page_window(limit=limit, offset=offset)
    validate_ordering(ordering, allowed_fields={"name", "updated_at"})
    try:
        return list_rebalances(limit=limit, offset=offset, search=search, ordering=ordering)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get(
    "/v1/portfolio-rebalance-configurations/discovery",
    response_model=ResourceDiscoveryResponse,
)
def rebalance_configurations_discovery():
    return resource_discovery(
        resource_id="binance-portfolio-rebalance-configurations",
        label="Portfolio Rebalance Configurations",
        item_label="rebalance configuration",
        identity_fields=["uid"],
        searchable_fields=["name", "description"],
        orderable_fields=["name", "updated_at"],
        columns=[
            {"id": "name", "header": "Configuration", "hideable": False},
            {"id": "strategy", "header": "Strategy"},
            {"id": "calendar_identifier", "header": "Calendar"},
            {"id": "rebalance_event", "header": "Market Event"},
            {"id": "rebalance_cadence", "header": "Cadence"},
        ],
    )


@router.post(
    "/v1/portfolio-rebalance-configurations", response_model=dict[str, Any], status_code=201
)
def rebalance_configuration_create(request: RebalanceCreateRequest = Body(...)):
    try:
        return create_rebalance(request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.get(
    "/v1/portfolio-rebalance-configurations/{configuration_uid}",
    response_model=dict[str, Any],
)
def rebalance_configuration_get(configuration_uid: str):
    item = get_rebalance(configuration_uid)
    if item is None:
        raise not_found("Rebalance configuration not found.")
    return item


@router.patch(
    "/v1/portfolio-rebalance-configurations/{configuration_uid}",
    response_model=dict[str, Any],
)
def rebalance_configuration_update(
    configuration_uid: str, request: RebalanceUpdateRequest = Body(...)
):
    try:
        return update_rebalance(configuration_uid, request)
    except Exception as exc:
        raise api_http_error(exc) from exc


@router.delete(
    "/v1/portfolio-rebalance-configurations/{configuration_uid}",
    response_model=dict[str, Any],
)
def rebalance_configuration_delete(configuration_uid: str):
    try:
        return delete_rebalance(configuration_uid)
    except Exception as exc:
        raise api_http_error(exc) from exc


__all__ = ["router"]
