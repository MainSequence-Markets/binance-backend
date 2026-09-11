"""HTTP shaping for durable Binance bars configuration resources."""

from __future__ import annotations

from src.market_data import (
    create_bar_configuration,
    delete_bar_configuration,
    get_bar_configuration,
    list_bar_configurations,
    resolve_bar_configuration,
    update_bar_configuration,
)

from ..portfolio_schemas import (
    BarConfigurationCreateRequest,
    BarConfigurationResolutionResponse,
    BarConfigurationResponse,
    BarConfigurationUpdateRequest,
)
from .common import collection_response


def _response(row: object) -> BarConfigurationResponse:
    if not hasattr(row, "model_dump"):
        raise TypeError("Bar configuration rows must provide model_dump().")
    return BarConfigurationResponse.model_validate(row.model_dump(mode="json"))


def list_configurations(
    *,
    limit: int,
    offset: int,
    search: str | None,
    enabled: bool | None,
    ordering: str,
):
    rows, total = list_bar_configurations(
        limit=limit,
        offset=offset,
        search=search,
        enabled=enabled,
        ordering=ordering,
    )
    return collection_response(
        items=[_response(row).model_dump(mode="json") for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


def create_configuration(
    request: BarConfigurationCreateRequest,
) -> BarConfigurationResponse:
    return _response(create_bar_configuration(**request.model_dump()))


def get_configuration(configuration_uid: str) -> BarConfigurationResponse | None:
    row = get_bar_configuration(configuration_uid)
    return _response(row) if row is not None else None


def update_configuration(
    configuration_uid: str,
    request: BarConfigurationUpdateRequest,
) -> BarConfigurationResponse:
    return _response(
        update_bar_configuration(
            configuration_uid,
            **request.model_dump(exclude_unset=True),
        )
    )


def delete_configuration(configuration_uid: str) -> dict:
    return delete_bar_configuration(configuration_uid)


def resolve_configuration(configuration_uid: str) -> BarConfigurationResolutionResponse:
    resolved = resolve_bar_configuration(configuration_uid)
    return BarConfigurationResolutionResponse(
        configuration=_response(resolved.configuration),
        dataset_identifier=str(resolved.time_index_meta_table.identifier),
        cadence=str(resolved.time_index_meta_table.cadence),
        columns=[column.name for column in resolved.storage.__table__.columns],
    )


__all__ = [
    "create_configuration",
    "delete_configuration",
    "get_configuration",
    "list_configurations",
    "resolve_configuration",
    "update_configuration",
]
