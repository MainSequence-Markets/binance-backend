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


def _ensure_markets_engine(models: Sequence[Any], **schema_kwargs: Any) -> Any:
    """Bootstrap the markets runtime once, reusing it on subsequent calls.

    ms-markets bootstrap is startup-scoped: ``msm.start_engine(...)`` registers MetaTables once and
    raises if it is called again in the same process with a *different* schema configuration (a
    different ``models`` set counts as different). The asset-registration helpers, the bars runner,
    and the asset-scope resolvers each need different model subsets, so calling ``start_engine``
    per-helper would crash on the second call.

    This helper makes bootstrap re-entrant: if a runtime is already up it is reused as-is (the
    caller's models must already be registered in it — see the note below); otherwise it bootstraps
    once with the requested models. So whichever helper runs first must request every model the
    process will need; for a bars run that union is assembled in the CLI runner.
    """

    import msm

    requested_models = list(models)
    if not requested_models:
        raise ValueError("_ensure_markets_engine requires at least one model.")

    try:
        # Reuse an already-initialized runtime instead of re-running start_engine with a
        # different schema config (which would raise "already initialized ...").
        return msm.get_runtime()
    except RuntimeError:
        pass

    _apply_runtime_data_source_uid(schema_kwargs)
    return msm.start_engine(models=requested_models, **schema_kwargs)


def _spot_markets_models(*, include_categories: bool) -> list[Any]:
    from msm.api.assets import AssetCategoryMembership, CurrencySpot

    models: list[Any] = list(CurrencySpot.__required_tables__)
    if include_categories:
        models.extend(AssetCategoryMembership.__required_tables__)
    return models


def _futures_markets_models(*, include_categories: bool) -> list[Any]:
    from msm.api.assets import AssetCategoryMembership
    from msm.api.derivatives import Future

    models: list[Any] = list(Future.__required_tables__)
    if include_categories:
        models.extend(AssetCategoryMembership.__required_tables__)
    return models


def create_spot_markets_runtime(
    *,
    include_categories: bool = False,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Initialize (or reuse) the ms-markets runtime for spot registration/resolution."""

    requested = _spot_markets_models(include_categories=include_categories)
    requested.extend(models or ())
    return _ensure_markets_engine(requested, **schema_kwargs)


def create_futures_markets_runtime(
    *,
    include_categories: bool = False,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Initialize (or reuse) the ms-markets runtime for futures registration/resolution."""

    requested = _futures_markets_models(include_categories=include_categories)
    requested.extend(models or ())
    return _ensure_markets_engine(requested, **schema_kwargs)


def register_bars_storage_runtime(
    storage_tables: Sequence[Any],
    *,
    include_spot_scope: bool = True,
    include_futures_scope: bool = False,
    **schema_kwargs: Any,
) -> Any:
    """Register Binance bar StorageTables and the asset models the updater scope needs.

    Binance bar StorageTables are storage-first ``PlatformTimeIndexMetaData`` models, registered
    through ``msm.start_engine(models=[...])`` (the documented bootstrap boundary) — not
    ``create_schemas`` and not a manual ``PlatformTimeIndexMetaData.register(...)``.

    The bars updater resolves its asset scope through the spot (and optionally futures) row APIs
    (``AssetCategory``, ``CurrencySpot``, ``AssetCategoryMembership``), whose tables must be in the
    same runtime. Because bootstrap is startup-scoped and re-entrant (see ``_ensure_markets_engine``),
    this is the first bootstrap in a bars run, so it must request the union of the bar StorageTables
    and those scope models up front; otherwise a later scope resolution would find the runtime
    missing models.
    """

    requested_tables = list(storage_tables)
    if not requested_tables:
        raise ValueError("register_bars_storage_runtime requires at least one storage table.")

    models: list[Any] = list(requested_tables)
    if include_spot_scope:
        models.extend(_spot_markets_models(include_categories=True))
    if include_futures_scope:
        models.extend(_futures_markets_models(include_categories=True))

    return _ensure_markets_engine(models, **schema_kwargs)


__all__ = [
    "create_futures_markets_runtime",
    "create_spot_markets_runtime",
    "register_bars_storage_runtime",
]
