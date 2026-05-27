from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

from ..settings import BINANCE_MARKETS_DATA_SOURCE_UID_ENV


def _apply_runtime_data_source_uid(schema_kwargs: dict[str, Any]) -> None:
    if "data_source_uid" in schema_kwargs:
        return

    data_source_uid = os.getenv(BINANCE_MARKETS_DATA_SOURCE_UID_ENV)
    if data_source_uid:
        schema_kwargs["data_source_uid"] = data_source_uid


def create_spot_markets_runtime(
    *,
    include_categories: bool = False,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Initialize the minimum ms-markets schemas needed by spot registration."""

    from msm.api.assets import AssetCategoryMembership, CurrencySpot

    _apply_runtime_data_source_uid(schema_kwargs)

    requested_models = list(models or ())
    if include_categories:
        requested_models.extend(AssetCategoryMembership.__required_tables__)

    if requested_models:
        return CurrencySpot.create_schemas(models=requested_models, **schema_kwargs)
    return CurrencySpot.create_schemas(**schema_kwargs)


def create_futures_markets_runtime(
    *,
    include_categories: bool = False,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Initialize the minimum ms-markets schemas needed by futures registration."""

    from msm.api.assets import AssetCategoryMembership
    from msm.api.derivatives import Future

    _apply_runtime_data_source_uid(schema_kwargs)

    requested_models = list(models or ())
    if include_categories:
        requested_models.extend(AssetCategoryMembership.__required_tables__)

    if requested_models:
        return Future.create_schemas(models=requested_models, **schema_kwargs)
    return Future.create_schemas(**schema_kwargs)


__all__ = ["create_futures_markets_runtime", "create_spot_markets_runtime"]
