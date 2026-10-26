"""Where the portfolio time series of this connector live (ms-markets ADR 0047, decision 5).

ms-markets owns the contracts of its portfolio time series (``PortfoliosTS``,
``PortfolioWeightsTS``, ``SignalWeightsTS``, ``PortfolioRebalanceStateTS``,
``PortfolioCalendarEventsTS``, ``PortfolioEventLedgerTS`` and ``InterpolatedPricesTS``); its core
tables in ``mainsequence.markets`` are the Markets-owned instances. This connector keeps its own
instances in the ``binance-connectors`` namespace (``binance_connectors__<contract>__main``),
migrated by ``src.migrations:migration`` and written by its updaters with ``output_table=``.

Which instance a configuration writes is recorded on the configuration itself, in its
``series_storage`` column:

- ``provider``: this connector's instances. Every configuration created since the cutover starts
  here, and :mod:`src.portfolios.series_cutover` moves an existing one here after copying its
  history.
- ``markets``: the core tables, for configurations whose history has not been copied yet. Their
  runs keep writing where their history is, so nothing is recomputed into an empty table.

A signal configuration places its signal weights; a portfolio configuration places its values,
weights, rebalance state, calendar events, event ledger and USD-M exposure signal. Interpolated
prices are a deterministic function of this connector's bars, so they follow the provider table
as soon as it is registered in the Environment.

The connector no longer attaches the ms-markets portfolio tables to its runtime: updaters bind
their output tables themselves, and readers resolve a storage class's ``TimeIndexMetaTable`` by
catalog lookup with :func:`registered_time_index_meta_table`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

SeriesStorage = Literal["markets", "provider"]
SERIES_STORAGE_MARKETS: SeriesStorage = "markets"
SERIES_STORAGE_PROVIDER: SeriesStorage = "provider"
SERIES_STORAGES: tuple[SeriesStorage, ...] = (SERIES_STORAGE_MARKETS, SERIES_STORAGE_PROVIDER)
SERIES_INSTANCE_KEY = "main"

__all__ = [
    "PortfolioSeriesTables",
    "SERIES_INSTANCE_KEY",
    "SERIES_STORAGES",
    "SERIES_STORAGE_MARKETS",
    "SERIES_STORAGE_PROVIDER",
    "SeriesStorage",
    "bind_signal_series",
    "interpolated_prices_storage_arguments",
    "normalize_series_storage",
    "portfolio_series_tables",
    "portfolio_signal_in_provider_instance",
    "provider_portfolio_calendar_events_storage",
    "provider_portfolio_event_ledger_storage",
    "provider_portfolio_rebalance_state_storage",
    "provider_portfolio_weights_storage",
    "provider_portfolios_storage",
    "provider_series_models",
    "provider_signal_weights_storage",
    "register_portfolio_series",
    "register_signal_series",
    "registered_time_index_meta_table",
    "registered_time_index_meta_table_or_none",
    "series_storage_of",
    "signal_weights_table",
]


def normalize_series_storage(value: Any) -> SeriesStorage:
    normalized = str(value or "").strip().lower()
    if normalized not in SERIES_STORAGES:
        raise ValueError("series_storage must be 'markets' or 'provider'.")
    return normalized  # type: ignore[return-value]


def series_storage_of(configuration: Any) -> SeriesStorage:
    """The configuration's ``series_storage``; rows read before the column existed are core."""

    return normalize_series_storage(getattr(configuration, "series_storage", None) or "markets")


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


def signal_weights_table(configuration: Any) -> type[Any] | None:
    """The signal-weights instance a signal configuration writes; ``None`` for the core table."""

    if series_storage_of(configuration) == SERIES_STORAGE_PROVIDER:
        return provider_signal_weights_storage()
    return None


@dataclass(frozen=True)
class PortfolioSeriesTables:
    """The instances one portfolio configuration writes (all provider-owned)."""

    values: type[Any]
    weights: type[Any]
    rebalance_state: type[Any]
    calendar_events: type[Any]
    event_ledger: type[Any]
    signal_weights: type[Any]


def portfolio_series_tables(configuration: Any) -> PortfolioSeriesTables | None:
    """The provider instances of a portfolio configuration; ``None`` while it is on core tables."""

    if series_storage_of(configuration) != SERIES_STORAGE_PROVIDER:
        return None
    return PortfolioSeriesTables(
        values=provider_portfolios_storage(),
        weights=provider_portfolio_weights_storage(),
        rebalance_state=provider_portfolio_rebalance_state_storage(),
        calendar_events=provider_portfolio_calendar_events_storage(),
        event_ledger=provider_portfolio_event_ledger_storage(),
        signal_weights=provider_signal_weights_storage(),
    )


def portfolio_signal_in_provider_instance(configuration: Any, signal_configuration: Any) -> bool:
    """Whether a portfolio's signal series lives in this connector's signal instance.

    A USD-M portfolio over a plain Universe holds its own exposure signal, placed with the
    portfolio; every other portfolio holds its signal configuration's signal.
    """

    if (
        getattr(configuration, "exposure_type", None) == "usdm_perpetual"
        and getattr(signal_configuration, "derived_universe_uid", None) is None
    ):
        return portfolio_series_tables(configuration) is not None
    return signal_weights_table(signal_configuration) is not None


def bind_signal_series(signal_uid: str, storage: type[Any]) -> Any:
    """Point Markets' reads of one signal at ``storage`` (``PortfolioDatasets.register_signal``).

    ``PortfolioDatasets.register`` binds only the signal a Portfolio row names
    (``Portfolio.signal_uid``). A signal configuration's own signal, read by signal uid, and a
    USD-M portfolio's exposure signal (its Portfolio row carries no ``signal_uid``) are bound
    with this call after their runs; the series cutover's moves bind (and on a rollback unbind)
    them through ms-markets' shared moves. It runs on the Markets API (write-policy resource
    ``portfolio-datasets``), verifies the
    table against the ``SignalWeightsTS`` contract as the Markets workload, and needs the signal's
    ``SignalMetadata`` row, which every signal run writes first.
    """

    from msm_portfolios.api.datasets import PortfolioDatasets

    return PortfolioDatasets.register_signal(
        {
            "signal_uid": str(signal_uid),
            "signal_meta_table_uid": str(registered_time_index_meta_table(storage).uid),
        }
    )


def register_signal_series(configuration: Any, *, signal_uid: str) -> Any | None:
    """Bind a provider signal configuration's signal to this connector's signal instance.

    ``None`` while the configuration is on the core table: Markets reads an unbound signal there.
    """

    table = signal_weights_table(configuration)
    if table is None:
        return None
    return bind_signal_series(signal_uid, table)


def register_portfolio_series(
    configuration: Any,
    signal_configuration: Any,
    *,
    portfolio_uid: Any,
    signal_uid: str | None = None,
) -> Any | None:
    """Record a provider portfolio's instance tables in the Markets catalog and reconcile it.

    ``PortfolioDatasets.register`` runs on the Markets API (write-policy resource
    ``portfolio-datasets``, ms-markets ADR 0047): values (and, for a spot portfolio, weights)
    always come from this connector's instances, the signal when it lives in this connector's
    signal instance. It is idempotent, so the portfolio Job calls it after every run of a
    portfolio on provider tables and the series cutover calls it once the history is copied.
    A portfolio still on core tables gets no catalog row, so Markets keeps reading its core
    tables. Markets verifies each table, so its workload needs ``data_viewer`` on them first.

    ``signal_uid`` is the portfolio's signal. When it lives in the signal instance it is also
    bound by uid (:func:`bind_signal_series`): ``register`` binds only a signal the Portfolio row
    names, and a USD-M Portfolio row names none.
    """

    tables = portfolio_series_tables(configuration)
    if tables is None:
        return None
    from msm_portfolios.api.datasets import PortfolioDatasets

    spot = getattr(configuration, "exposure_type", None) == "spot_currency"
    signal_table = (
        tables.signal_weights
        if portfolio_signal_in_provider_instance(configuration, signal_configuration)
        else None
    )
    registration = {
        "portfolio_uid": str(portfolio_uid),
        "values_meta_table_uid": str(registered_time_index_meta_table(tables.values).uid),
        "weights_meta_table_uid": (
            str(registered_time_index_meta_table(tables.weights).uid) if spot else None
        ),
        "signal_meta_table_uid": (
            None
            if signal_table is None
            else str(registered_time_index_meta_table(signal_table).uid)
        ),
    }
    state = PortfolioDatasets.register(registration, reconcile=True)
    if signal_table is not None and signal_uid:
        bind_signal_series(signal_uid, signal_table)
    return state


def interpolated_prices_storage_arguments(*, provider_registered: bool) -> dict[str, Any]:
    """``InterpolatedPrices`` keyword arguments that place its table in this namespace.

    Empty (the Markets table) until the provider table is registered in the Environment.
    """

    if not provider_registered:
        return {}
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
