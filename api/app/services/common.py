from __future__ import annotations

import json
from typing import Any

from msm.api.http import (
    BulkActionDefinition,
    ResourceBooleanFilter,
    ResourceColumn,
    ResourceDescriptor,
    ResourceIdentity,
    ResourceListControls,
    ResourceListDiscovery,
    ResourceSearchControl,
    ResourceTextFilter,
    build_resource_collection,
)

from ..schemas import ResourceCollection, ResourceDiscoveryResponse


def json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def validate_page_window(*, limit: int, offset: int) -> None:
    if offset % limit:
        from ..errors import bad_request

        raise bad_request("offset must be an exact multiple of limit.")


def validate_ordering(ordering: str, *, allowed_fields: set[str]) -> None:
    if ordering.removeprefix("-") not in allowed_fields:
        from ..errors import bad_request

        allowed = ", ".join(sorted(allowed_fields))
        raise bad_request(f"ordering must name one of: {allowed} (prefix '-' for descending).")


def collection_response(
    *, items: list[Any], total: int, limit: int, offset: int
) -> ResourceCollection:
    serialized = [
        json_safe(item.model_dump(mode="json") if hasattr(item, "model_dump") else item)
        for item in items
    ]
    response = build_resource_collection(
        items=serialized,
        limit=limit,
        offset=offset,
        total_items=total,
    )
    return ResourceCollection.model_validate(response.model_dump(by_alias=True))


def resource_discovery(
    *,
    resource_id: str,
    label: str,
    item_label: str,
    identity_fields: list[str],
    columns: list[dict[str, Any]],
    actions: list[dict[str, Any]] | None = None,
    searchable_fields: list[str] | None = None,
    filterable_fields: list[str] | None = None,
    filter_types: dict[str, str] | None = None,
    orderable_fields: list[str] | None = None,
) -> ResourceDiscoveryResponse:
    normalized_columns: list[ResourceColumn] = []
    for column in columns:
        raw_id = str(column["id"])
        normalized_columns.append(
            ResourceColumn.model_validate(
                {
                    "default_visible": True,
                    "hideable": True,
                    **column,
                    "id": raw_id.replace("_", "-"),
                    "value_path": column.get("value_path", raw_id.replace("-", "_")),
                    "data_type": column.get("data_type", "text"),
                }
            )
        )
    filters = []
    for field in filterable_fields or []:
        filter_type = (filter_types or {}).get(field, "text")
        filter_label = field.replace("_", " ").title()
        if filter_type == "boolean":
            filters.append(ResourceBooleanFilter(key=field, label=filter_label))
        elif filter_type == "text":
            filters.append(ResourceTextFilter(key=field, label=filter_label))
        else:
            raise ValueError(f"Unsupported resource discovery filter type {filter_type!r}.")
    return ResourceDiscoveryResponse(
        resource=ResourceDescriptor(
            id=resource_id,
            label=label,
            item_label=item_label,
            identity=ResourceIdentity(fields=identity_fields),
        ),
        list=ResourceListDiscovery(
            controls=ResourceListControls(
                search=(
                    ResourceSearchControl(
                        placeholder=f"Search {label.lower()}",
                        fields=searchable_fields,
                    )
                    if searchable_fields
                    else None
                ),
                filters=filters,
                ordering=orderable_fields or [],
            ),
            columns=normalized_columns,
        ),
        bulk_actions=[BulkActionDefinition.model_validate(action) for action in actions or []],
    )
