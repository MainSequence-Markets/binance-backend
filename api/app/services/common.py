from __future__ import annotations

import json
from typing import Any

from ..schemas import PageInfo, ResourceCollection, ResourceDiscoveryResponse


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
    return ResourceCollection(
        items=serialized,
        pageInfo=PageInfo(
            pageIndex=offset // limit,
            pageSize=limit,
            totalItems=total,
            hasNextPage=offset + len(serialized) < total,
            hasPreviousPage=offset > 0,
        ),
    )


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
    normalized_columns = []
    for column in columns:
        raw_id = str(column["id"])
        normalized_columns.append(
            {
                "default_visible": True,
                "hideable": True,
                **column,
                "id": raw_id.replace("_", "-"),
                "value_path": column.get("value_path", raw_id.replace("-", "_")),
                "data_type": column.get("data_type", "text"),
            }
        )
    return ResourceDiscoveryResponse(
        contract="command-center.resource_discovery@v1",
        resource={
            "id": resource_id,
            "label": label,
            "item_label": item_label,
            "identity": {"fields": identity_fields},
        },
        list={
            "controls": {
                "search": (
                    {"placeholder": f"Search {label.lower()}", "fields": searchable_fields}
                    if searchable_fields
                    else None
                ),
                "filters": [
                    {
                        "key": field,
                        "label": field.replace("_", " ").title(),
                        "type": (filter_types or {}).get(field, "text"),
                    }
                    for field in (filterable_fields or [])
                ],
                "ordering": orderable_fields or [],
            },
            "columns": normalized_columns,
        },
        bulk_actions=actions or [],
    )
