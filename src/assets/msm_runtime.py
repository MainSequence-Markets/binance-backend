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
    """Attach the markets runtime once, reusing it on subsequent calls.

    Under mainsequence 4.2.x / ms-markets 0.0.26 (ADR 0006), ``msm.start_engine(...)`` is
    **attach-only**: it attaches the requested models from the finalized MetaTable catalog and does
    **not** register/create tables. Tables must already be migrated into the catalog by the
    ``metatables`` migration engine with this project's ``src.migrations:migration`` provider:
    locally with ``metatables --local migrations upgrade --provider src.migrations:migration``, in
    hosted environments by the deployment workflow's migration Job. If a requested model has no
    catalog row, ``start_engine`` raises ``CatalogBootstrapError`` telling you to run migrations
    first.

    ``start_engine`` is also startup-scoped: it raises if called again in the same process with a
    *different* schema configuration. This helper makes attachment re-entrant: if a runtime is
    already up it is reused as-is; otherwise it attaches once with the requested models. So whichever
    caller runs first must request every model the process will need (for a bars run that union is
    assembled in :func:`attach_bars_runtime`).
    """

    import msm
    from msm.bootstrap import get_runtime

    requested_models = list(models)
    if not requested_models:
        raise ValueError("_ensure_markets_engine requires at least one model.")

    try:
        # Reuse an already-attached runtime instead of re-running start_engine with a
        # different schema config (which would raise "already initialized ...").
        # `get_runtime` lives in `msm.bootstrap`; it is no longer re-exported as
        # `msm.get_runtime` in ms-markets >= 0.0.44, so import it from there.
        return get_runtime()
    except RuntimeError:
        pass

    _apply_runtime_data_source_uid(schema_kwargs)
    return msm.start_engine(models=requested_models, **schema_kwargs)


def _spot_markets_models(*, include_categories: bool) -> list[Any]:
    from msm.api.assets import AssetCategoryMembership, CurrencySpot
    from msm.data_nodes.assets.storage import AssetSnapshotsStorage

    # Deferred import avoids a cycle (binance_asset_characteristics imports this module at top).
    from .binance_asset_characteristics import BinanceAssetCharacteristicsTable

    models: list[Any] = list(CurrencySpot.__required_tables__)
    if include_categories:
        models.extend(AssetCategoryMembership.__required_tables__)
    # Attach the Binance asset-characteristics sidecar (ADR 0001). Spot registration writes it, and
    # ms-markets >= 0.0.44 resolves a model's MetaTable from the *bound class* (set on attach), so the
    # table must be attached here for its CRUD to resolve through the runtime context.
    models.append(BinanceAssetCharacteristicsTable)
    models.append(AssetSnapshotsStorage)
    return models


def _futures_markets_models(*, include_categories: bool) -> list[Any]:
    from msm.api.assets import AssetCategoryMembership
    from msm.api.derivatives import Future
    from msm.data_nodes.assets.storage import AssetSnapshotsStorage

    from .binance_asset_characteristics import BinanceAssetCharacteristicsTable

    models: list[Any] = list(Future.__required_tables__)
    if include_categories:
        models.extend(AssetCategoryMembership.__required_tables__)
    models.append(BinanceAssetCharacteristicsTable)
    models.append(AssetSnapshotsStorage)
    return models


def create_spot_markets_runtime(
    *,
    include_categories: bool = False,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Attach (or reuse) the ms-markets runtime for spot resolution. Tables must be migrated first."""

    requested = _spot_markets_models(include_categories=include_categories)
    requested.extend(models or ())
    return _ensure_markets_engine(requested, **schema_kwargs)


def create_futures_markets_runtime(
    *,
    include_categories: bool = False,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Attach (or reuse) the ms-markets runtime for futures resolution. Tables must be migrated first."""

    requested = _futures_markets_models(include_categories=include_categories)
    requested.extend(models or ())
    return _ensure_markets_engine(requested, **schema_kwargs)


def _api_portfolio_models() -> list[Any]:
    from msm_portfolios.models import portfolio_sqlalchemy_models

    # The API reads the canonical PortfolioEventLedgerTS and derives every
    # accounting projection in memory. It never writes projection tables.
    return list(portfolio_sqlalchemy_models())


def create_api_markets_runtime(**schema_kwargs: Any) -> Any:
    """Attach the complete model union required by the Binance capability API.

    Runtime attachment is process-scoped in ms-markets, so the API must declare its complete model
    set before any request-level service tries to reuse it.
    """

    from msm.data_nodes.accounts.storage import AccountHoldingsStorage
    from msm.models import AccountHoldingsSetTable, AccountTable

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
        *_spot_markets_models(include_categories=True),
        *_futures_markets_models(include_categories=True),
        AccountTable,
        AccountHoldingsSetTable,
        AccountHoldingsStorage,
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
        *_api_portfolio_models(),
        *project_portfolio_configuration_models(),
    ]
    deduplicated = list(dict.fromkeys(requested))
    return _ensure_markets_engine(deduplicated, **schema_kwargs)


def create_portfolio_markets_runtime(
    *,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Attach the complete canonical and connector-owned portfolio model graph."""

    from msm_portfolios.models import portfolio_sqlalchemy_models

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
        *_spot_markets_models(include_categories=True),
        UniverseSourceTable,
        AssetUniverseTable,
        DerivedUniverseTable,
        DerivedUniverseMappingTable,
        BaseCurrencyMarketCapStorage,
        trade_time_bars_storage("1d"),
        BinancePerpetualFundingRateStorage,
        BinancePortfolioMarkStorage,
        *project_market_data_configuration_models(),
        *portfolio_sqlalchemy_models(),
        *project_portfolio_configuration_models(),
        *(models or ()),
    ]
    return _ensure_markets_engine(list(dict.fromkeys(requested)), **schema_kwargs)


def create_universe_markets_runtime(
    *,
    models: Sequence[Any] | None = None,
    **schema_kwargs: Any,
) -> Any:
    """Attach the complete Universe and observed market-cap model graph."""

    from msm.api.assets import AssetCategoryMembership

    from ..data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from ..universes.derived_registry import (
        DerivedUniverseMappingTable,
        DerivedUniverseTable,
    )
    from ..universes.registry import AssetUniverseTable
    from ..universes.sources import UniverseSourceTable

    requested: list[Any] = [
        *_spot_markets_models(include_categories=True),
        *AssetCategoryMembership.__required_tables__,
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
    """Attach the runtime for a bars run: the bar StorageTables plus the asset scope models.

    Under ADR 0006 this only **attaches** already-migrated MetaTables; it does not register them.
    The bar StorageTables (and the ``BinanceAssetCharacteristics`` sidecar) are registered by the
    ``metatables`` migration engine via this project's ``src.migrations:migration`` provider
    (locally ``metatables --local migrations upgrade --provider src.migrations:migration``; hosted
    environments through the deployment workflow's migration Job). If they are not migrated yet,
    ``start_engine`` raises ``CatalogBootstrapError`` with migrate-first guidance.

    The bars updater resolves its asset scope through the spot (and optionally futures) row APIs
    (``AssetCategory``, ``CurrencySpot``, ``AssetCategoryMembership``), whose tables must be attached
    in the same runtime. Because attachment is startup-scoped and re-entrant (see
    :func:`_ensure_markets_engine`), this is the first attach in a bars run, so it requests the union
    of the bar StorageTables and those scope models up front.
    """

    requested_tables = list(storage_tables)
    if not requested_tables:
        raise ValueError("attach_bars_runtime requires at least one storage table.")

    models: list[Any] = list(requested_tables)
    if include_spot_scope:
        models.extend(_spot_markets_models(include_categories=True))
    if include_futures_scope:
        models.extend(_futures_markets_models(include_categories=True))

    return _ensure_markets_engine(models, **schema_kwargs)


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
