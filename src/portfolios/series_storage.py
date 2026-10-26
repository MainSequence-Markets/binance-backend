"""Where the portfolio time series of this connector live (ms-markets ADR 0047, decision 5).

ms-markets owns the contracts of its portfolio time series (``PortfoliosTS``,
``PortfolioWeightsTS``, ``SignalWeightsTS``, ``PortfolioRebalanceStateTS``,
``PortfolioCalendarEventsTS``, ``PortfolioEventLedgerTS`` and ``InterpolatedPricesTS``); its core
tables in ``mainsequence.markets`` are the Markets-owned instances. This connector writes and reads
only its own instances in the ``binance-connectors`` namespace
(``binance_connectors__<contract>__main`` and ``binance_connectors__interpolated_prices__<suffix>``),
migrated by ``src.migrations:migration``: every signal, the USD-M exposure signal, calendar events,
rebalance state, weights, values and the event ledger. There is no switch back to the core tables;
only the one-off ``binance-connectors portfolio move-series`` reads or writes them.

The connector does not attach the ms-markets portfolio tables to its runtime: updaters bind their
output tables themselves, and readers resolve a storage class's ``TimeIndexMetaTable`` by catalog
lookup with :func:`registered_time_index_meta_table`. After each run the Jobs record the instances
in the Markets portfolio catalog, so Markets reads them by table uid.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SERIES_INSTANCE_KEY = "main"

__all__ = [
    "PortfolioSeriesTables",
    "SERIES_INSTANCE_KEY",
    "bind_signal_series",
    "interpolated_prices_storage_arguments",
    "portfolio_series_tables",
    "provider_portfolio_calendar_events_storage",
    "provider_portfolio_event_ledger_storage",
    "provider_portfolio_rebalance_state_storage",
    "provider_portfolio_weights_storage",
    "provider_portfolios_storage",
    "provider_series_models",
    "provider_signal_weights_storage",
    "register_portfolio_series",
    "registered_time_index_meta_table",
    "registered_time_index_meta_table_or_none",
]


def _project_namespace() -> str:
    from msm.settings import markets_configured_namespace

    from ..settings import PROJECT_NAMESPACE

    return markets_configured_namespace(PROJECT_NAMESPACE)


def _instance_arguments() -> dict[str, Any]:
    from msm.base import MarketsBase

    from ..settings import PROJECT_TABLE_APP

    return {
        "instance_key": SERIES_INSTANCE_KEY,
        "namespace": _project_namespace(),
        "storage_app": PROJECT_TABLE_APP,
        "base": MarketsBase,
    }


def provider_portfolios_storage() -> type[Any]:
    """``binance_connectors__portfoliosts__main``: portfolio values."""

    from msm_portfolios.time_index.contract_instances import configured_portfolios_storage

    return configured_portfolios_storage(**_instance_arguments())


def provider_portfolio_weights_storage() -> type[Any]:
    """``binance_connectors__portfolioweightsts__main``: executed portfolio weights."""

    from msm_portfolios.time_index.contract_instances import configured_portfolio_weights_storage

    return configured_portfolio_weights_storage(**_instance_arguments())


def provider_signal_weights_storage() -> type[Any]:
    """``binance_connectors__signalweightsts__main``: signal weights."""

    from msm_portfolios.time_index.contract_instances import configured_signal_weights_storage

    return configured_signal_weights_storage(**_instance_arguments())


def provider_portfolio_rebalance_state_storage() -> type[Any]:
    """``binance_connectors__portfoliorebalancestatets__main``: rebalance intents and fills."""

    from msm_portfolios.time_index.contract_instances import (
        configured_portfolio_rebalance_state_storage,
    )

    return configured_portfolio_rebalance_state_storage(**_instance_arguments())


def provider_portfolio_calendar_events_storage() -> type[Any]:
    """``binance_connectors__portfoliocalendareventsts__main``: session open and close events."""

    from msm_portfolios.time_index.contract_instances import (
        configured_portfolio_calendar_events_storage,
    )

    return configured_portfolio_calendar_events_storage(**_instance_arguments())


def provider_portfolio_event_ledger_storage() -> type[Any]:
    """``binance_connectors__portfolioeventledgerts__main``: the USD-M position-aware ledger."""

    from msm_portfolios.time_index.contract_instances import (
        configured_portfolio_event_ledger_storage,
    )

    return configured_portfolio_event_ledger_storage(**_instance_arguments())


def provider_series_models() -> list[type[Any]]:
    """The six contract instances ``src.migrations:migration`` creates and registers."""

    return [
        provider_portfolios_storage(),
        provider_portfolio_weights_storage(),
        provider_signal_weights_storage(),
        provider_portfolio_rebalance_state_storage(),
        provider_portfolio_calendar_events_storage(),
        provider_portfolio_event_ledger_storage(),
    ]


@dataclass(frozen=True)
class PortfolioSeriesTables:
    """The instances every portfolio of this connector writes."""

    values: type[Any]
    weights: type[Any]
    rebalance_state: type[Any]
    calendar_events: type[Any]
    event_ledger: type[Any]
    signal_weights: type[Any]


def portfolio_series_tables() -> PortfolioSeriesTables:
    """This connector's portfolio instances."""

    return PortfolioSeriesTables(
        values=provider_portfolios_storage(),
        weights=provider_portfolio_weights_storage(),
        rebalance_state=provider_portfolio_rebalance_state_storage(),
        calendar_events=provider_portfolio_calendar_events_storage(),
        event_ledger=provider_portfolio_event_ledger_storage(),
        signal_weights=provider_signal_weights_storage(),
    )


def bind_signal_series(signal_uid: str) -> Any:
    """Point Markets' reads of one signal at this connector's signal instance.

    ``PortfolioDatasets.register`` binds only the signal a Portfolio row names
    (``Portfolio.signal_uid``). A signal configuration's own signal, read by signal uid, and a
    USD-M portfolio's exposure signal (its Portfolio row carries no ``signal_uid``) are bound
    with ``PortfolioDatasets.register_signal`` after their runs. It runs on the Markets API
    (write-policy resource ``portfolio-datasets``), verifies the table against the
    ``SignalWeightsTS`` contract as the Markets workload, and needs the signal's
    ``SignalMetadata`` row, which every signal run writes first.
    """

    from msm_portfolios.api.datasets import PortfolioDatasets

    return PortfolioDatasets.register_signal(
        {
            "signal_uid": str(signal_uid),
            "signal_meta_table_uid": str(
                registered_time_index_meta_table(provider_signal_weights_storage()).uid
            ),
        }
    )


def register_portfolio_series(
    *,
    portfolio_uid: Any,
    exposure_type: str,
    signal_uid: str | None = None,
) -> Any:
    """Record a portfolio's instance tables in the Markets catalog and reconcile it.

    ``PortfolioDatasets.register`` runs on the Markets API (write-policy resource
    ``portfolio-datasets``, ms-markets ADR 0047): values, weights for a spot portfolio, and the
    signal instance. It is idempotent, so the portfolio Job (and the legacy category builder)
    calls it after every run. Markets verifies each table, so its workload needs ``data_viewer``
    on them first.

    ``signal_uid`` is the portfolio's signal; it is also bound by uid
    (:func:`bind_signal_series`): ``register`` binds only a signal the Portfolio row names, and a
    USD-M Portfolio row names none.
    """

    from msm_portfolios.api.datasets import PortfolioDatasets

    tables = portfolio_series_tables()
    registration = {
        "portfolio_uid": str(portfolio_uid),
        "values_meta_table_uid": str(registered_time_index_meta_table(tables.values).uid),
        "weights_meta_table_uid": (
            str(registered_time_index_meta_table(tables.weights).uid)
            if exposure_type == "spot_currency"
            else None
        ),
        "signal_meta_table_uid": str(registered_time_index_meta_table(tables.signal_weights).uid),
    }
    state = PortfolioDatasets.register(registration, reconcile=True)
    if signal_uid:
        bind_signal_series(signal_uid)
    return state


def interpolated_prices_storage_arguments() -> dict[str, Any]:
    """``InterpolatedPrices`` keyword arguments that place its table in this namespace."""

    from msm.base import MarketsBase

    from ..settings import PROJECT_TABLE_APP

    return {
        "storage_namespace": _project_namespace(),
        "storage_app": PROJECT_TABLE_APP,
        "storage_base": MarketsBase,
    }


def registered_time_index_meta_table_or_none(storage: type[Any]) -> Any | None:
    """The registered ``TimeIndexMetaTable`` of ``storage``, or ``None`` when not migrated.

    A bound class (attached or already used by an updater) answers without a catalog call.
    """

    bound = getattr(storage, "get_time_index_meta_table", lambda: None)()
    if bound is not None:
        return bound

    from .interpolated_prices_schema import find_time_index_meta_table_by_physical_name

    meta_table = find_time_index_meta_table_by_physical_name(storage.__table__.name)
    if meta_table is not None:
        bind = getattr(storage, "_bind_meta_table", None)
        if callable(bind):
            bind(meta_table)
    return meta_table


def registered_time_index_meta_table(storage: type[Any]) -> Any:
    """The registered ``TimeIndexMetaTable`` of ``storage``; raises when it is not migrated."""

    meta_table = registered_time_index_meta_table_or_none(storage)
    if meta_table is None:
        raise LookupError(
            f"{storage.__table__.name} is not registered in this Environment's MetaTables "
            "catalog; run the deployment migration Job (locally: metatables --local migrations "
            "upgrade --provider src.migrations:migration)."
        )
    return meta_table


# Transitional until the configuration column goes (next commit).
SERIES_STORAGE_MARKETS = "markets"
SERIES_STORAGE_PROVIDER = "provider"
SERIES_STORAGES = (SERIES_STORAGE_MARKETS, SERIES_STORAGE_PROVIDER)
SeriesStorage = str


def normalize_series_storage(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized not in SERIES_STORAGES:
        raise ValueError("series_storage must be 'markets' or 'provider'.")
    return normalized


def series_storage_of(configuration: Any) -> str:
    return normalize_series_storage(getattr(configuration, "series_storage", None) or "markets")
