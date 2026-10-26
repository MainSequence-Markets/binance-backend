"""Process runtime for binance-connectors (ms-markets ADR 0047).

Every entrypoint (CLI commands, Job launchers, the API's startup) calls one of the ``create_*``
helpers below before its first ms-markets call. Each helper:

1. selects ms-markets' remote row backend (:func:`src.markets_api.use_markets_api`), so the
   ``msm.api`` row calls on Markets registries (assets, categories, calendars, accounts, holdings,
   portfolios, signal metadata ...) run on the Markets API; and
2. attaches this connector's own tables (namespace ``binance-connectors``) with
   ``msm.start_engine``. Their foreign keys to Markets tables (``AssetTable``, ``AccountTable``,
   ``AssetCategoryTable`` ...) are references by physical name, not attachments, so the process
   holds no grant on ``mainsequence.markets``.

``msm.start_engine(...)`` is attach-only (ADR 0006): the tables must already be migrated by the
``metatables`` migration engine with ``src.migrations:migration`` (locally
``metatables --local migrations upgrade --provider src.migrations:migration``; hosted environments
through the deployment workflow's migration Job). It is also startup-scoped: a second call with a
different model selection raises, so whichever helper runs first in a process must request every
own table the process needs; :func:`_ensure_markets_engine` reuses the runtime afterwards.
"""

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


def _require_own_tables(models: Sequence[Any]) -> None:
    """Refuse any table outside the connector's namespace (Markets tables in particular)."""

    from msm.settings import markets_configured_namespace

    from ..settings import PROJECT_NAMESPACE

    own_namespace = markets_configured_namespace(PROJECT_NAMESPACE)
    refused = []
    for model in models:
        table = getattr(model, "__table__", None)
        namespace = (getattr(table, "info", None) or {}).get("namespace")
        if namespace != own_namespace:
            refused.append(getattr(model, "__name__", str(model)))
    if refused:
        raise ValueError(
            "The connector attaches only its own binance-connectors tables; reach Markets "
            f"tables through the Markets API (src.markets_api) instead of attaching {refused!r}."
        )


def _ensure_markets_engine(models: Sequence[Any], **schema_kwargs: Any) -> Any:
    """Select the Markets API for registries and attach the own tables once per process.

    If a runtime is already up it is reused as-is; otherwise the remote backend is selected and
    ``msm.start_engine`` attaches ``models``, which must all be this connector's own tables.
    """

    import msm
    from msm.bootstrap import get_runtime

    from ..markets_api import use_markets_api

    requested_models = list(models)
    if not requested_models:
        raise ValueError("_ensure_markets_engine requires at least one model.")
    _require_own_tables(requested_models)

    use_markets_api()
    try:
        # Reuse an already-attached runtime instead of re-running start_engine with a
        # different schema config (which would raise "already initialized ...").
        return get_runtime()
    except RuntimeError:
        pass

    _apply_runtime_data_source_uid(schema_kwargs)
    return msm.start_engine(models=requested_models, **schema_kwargs)


def _asset_models() -> list[Any]:
    # Deferred import avoids a cycle (binance_asset_characteristics imports this module at top).
    from .binance_asset_characteristics import BinanceAssetCharacteristicsTable

    # The Binance asset-characteristics sidecar (ADR 0001): registration writes it and every
    # asset scope reads it. Its CRUD resolves through the bound class, so it is attached.
    return [BinanceAssetCharacteristicsTable]


def _spot_markets_models(*, include_categories: bool = False) -> list[Any]:
    """Own tables of a spot process; categories are Markets registries, read through the API."""

    _ = include_categories
    return _asset_models()


def _futures_markets_models(*, include_categories: bool = False) -> list[Any]:
    """Own tables of a futures process; categories are Markets registries, read through the API."""

    _ = include_categories
    return _asset_models()


def create_spot_markets_runtime(
    *,
    include_categories: bool = False,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Attach (or reuse) the runtime of a spot process. Tables must be migrated first.

    ``include_categories`` is accepted for compatibility; AssetCategory and its memberships are
    Markets registries reached through the Markets API.
    """

    requested = _spot_markets_models(include_categories=include_categories)
    requested.extend(models or ())
    return _ensure_markets_engine(list(dict.fromkeys(requested)), **schema_kwargs)


def create_futures_markets_runtime(
    *,
    include_categories: bool = False,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Attach (or reuse) the runtime of a futures process. Tables must be migrated first."""

    requested = _futures_markets_models(include_categories=include_categories)
    requested.extend(models or ())
    return _ensure_markets_engine(list(dict.fromkeys(requested)), **schema_kwargs)


def create_api_markets_runtime(**schema_kwargs: Any) -> Any:
    """Attach the complete own-table union required by the Binance capability API.

    Runtime attachment is process-scoped in ms-markets, so the API must declare its complete model
    set before any request-level service tries to reuse it.
    """

    from ..account.binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )
    from ..data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from ..data_nodes.binance_bars_storage import trade_time_bars_storage
    from ..funding.storage import BinancePerpetualFundingRateStorage
    from ..market_data import project_market_data_configuration_models
    from ..portfolios.configurations import project_portfolio_configuration_models
    from ..portfolios.marks import BinancePortfolioMarkStorage
    from ..universes.derived_registry import (
        DerivedUniverseMappingTable,
        DerivedUniverseTable,
    )
    from ..universes.registry import AssetUniverseTable
    from ..universes.sources import UniverseSourceTable

    requested: list[Any] = [
        *_asset_models(),
        BinanceSpotAccountDetails,
        BinanceFuturesAccountDetail,
        UniverseSourceTable,
        AssetUniverseTable,
        DerivedUniverseTable,
        DerivedUniverseMappingTable,
        BaseCurrencyMarketCapStorage,
        trade_time_bars_storage("1d"),
        BinancePerpetualFundingRateStorage,
        BinancePortfolioMarkStorage,
        *project_market_data_configuration_models(),
        *project_portfolio_configuration_models(),
    ]
    deduplicated = list(dict.fromkeys(requested))
    return _ensure_markets_engine(deduplicated, **schema_kwargs)


def create_portfolio_markets_runtime(
    *,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Attach the connector-owned portfolio model graph.

    The portfolio updaters bind their output tables themselves, by MetaTables catalog lookup;
    the Markets registries they touch (Portfolio, SignalMetadata, Calendar) are row calls on the
    Markets API.
    """

    from ..data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from ..data_nodes.binance_bars_storage import trade_time_bars_storage
    from ..funding.storage import BinancePerpetualFundingRateStorage
    from ..market_data import project_market_data_configuration_models
    from ..portfolios.configurations import project_portfolio_configuration_models
    from ..portfolios.marks import BinancePortfolioMarkStorage
    from ..universes.derived_registry import (
        DerivedUniverseMappingTable,
        DerivedUniverseTable,
    )
    from ..universes.registry import AssetUniverseTable
    from ..universes.sources import UniverseSourceTable

    requested: list[Any] = [
        *_asset_models(),
        UniverseSourceTable,
        AssetUniverseTable,
        DerivedUniverseTable,
        DerivedUniverseMappingTable,
        BaseCurrencyMarketCapStorage,
        trade_time_bars_storage("1d"),
        BinancePerpetualFundingRateStorage,
        BinancePortfolioMarkStorage,
        *project_market_data_configuration_models(),
        *project_portfolio_configuration_models(),
        *(models or ()),
    ]
    return _ensure_markets_engine(list(dict.fromkeys(requested)), **schema_kwargs)


def create_universe_markets_runtime(
    *,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Attach the Universe and observed market-cap model graph."""

    from ..data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from ..universes.derived_registry import (
        DerivedUniverseMappingTable,
        DerivedUniverseTable,
    )
    from ..universes.registry import AssetUniverseTable
    from ..universes.sources import UniverseSourceTable

    requested: list[Any] = [
        *_asset_models(),
        UniverseSourceTable,
        AssetUniverseTable,
        DerivedUniverseTable,
        DerivedUniverseMappingTable,
        BaseCurrencyMarketCapStorage,
        *(models or ()),
    ]
    return _ensure_markets_engine(list(dict.fromkeys(requested)), **schema_kwargs)


def attach_bars_runtime(
    storage_tables: Sequence[Any],
    *,
    include_spot_scope: bool = True,
    include_futures_scope: bool = False,
    **schema_kwargs: Any,
) -> Any:
    """Attach the runtime for a bars run: the bar StorageTables plus the asset sidecar.

    Under ADR 0006 this only **attaches** already-migrated MetaTables; it does not register them.
    The bar StorageTables (and the ``BinanceAssetCharacteristics`` sidecar) are registered by the
    ``metatables`` migration engine via this project's ``src.migrations:migration`` provider
    (locally ``metatables --local migrations upgrade --provider src.migrations:migration``; hosted
    environments through the deployment workflow's migration Job). If they are not migrated yet,
    ``start_engine`` raises ``CatalogBootstrapError`` with migrate-first guidance.

    The bars updater resolves its asset scope through the Markets API (``AssetCategory``,
    ``AssetCategoryMembership``, ``Asset``) and the attached characteristics sidecar. Because
    attachment is startup-scoped and re-entrant (see :func:`_ensure_markets_engine`), this is the
    first attach in a bars run, so it requests the bar StorageTables and the sidecar up front.
    """

    requested_tables = list(storage_tables)
    if not requested_tables:
        raise ValueError("attach_bars_runtime requires at least one storage table.")

    models: list[Any] = list(requested_tables)
    if include_spot_scope or include_futures_scope:
        models.extend(_asset_models())

    return _ensure_markets_engine(list(dict.fromkeys(models)), **schema_kwargs)


# Back-compat alias: the helper was named for runtime registration before ADR 0006 made
# start_engine attach-only.
register_bars_storage_runtime = attach_bars_runtime


__all__ = [
    "attach_bars_runtime",
    "create_futures_markets_runtime",
    "create_api_markets_runtime",
    "create_portfolio_markets_runtime",
    "create_spot_markets_runtime",
    "create_universe_markets_runtime",
    "register_bars_storage_runtime",
]
