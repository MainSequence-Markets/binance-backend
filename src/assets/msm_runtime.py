from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

from ..settings import BINANCE_MARKETS_DATA_SOURCE_UID_ENV


def create_spot_markets_runtime(
    *,
    include_categories: bool = False,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Initialize the minimum ms-markets schemas needed by spot registration."""

    from msm.api.assets import AssetCategoryMembership, CurrencySpot

    if "data_source_uid" not in schema_kwargs:
        data_source_uid = os.getenv(BINANCE_MARKETS_DATA_SOURCE_UID_ENV)
        if data_source_uid:
            schema_kwargs["data_source_uid"] = data_source_uid

    requested_models = list(models or ())
    if include_categories:
        requested_models.extend(AssetCategoryMembership.__required_tables__)

    if requested_models:
        return CurrencySpot.create_schemas(models=requested_models, **schema_kwargs)
    return CurrencySpot.create_schemas(**schema_kwargs)


__all__ = ["create_spot_markets_runtime"]
