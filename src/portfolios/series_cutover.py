"""One-off move of signal and portfolio history into this connector's instances (ms-markets ADR 0047).

Configurations created before revision 0019 keep ``series_storage = "markets"``: their signal
weights, portfolio values, weights, rebalance state and USD-M ledger sit in the ms-markets core
tables, and their runs keep writing there. ``binance-connectors portfolio move-series`` moves them:

1. For each signal configuration on ``markets``: copy its signal-weights rows from the core table
   into ``binance_connectors__signalweightsts__main``, check that both hold the same rows, set
   ``series_storage = "provider"``, then bind the signal to the instance in Markets with
   ``PortfolioDatasets.register_signal``.
2. For each portfolio configuration on ``markets``: copy its values, weights, rebalance state and
   event ledger (and, for a USD-M portfolio over a plain Universe, its exposure signal) the same
   way, set ``series_storage = "provider"``, then register its instances in the Markets portfolio
   catalog with ``PortfolioDatasets.register`` (and bind its signal by uid). Until that row
   exists, Markets reads the core tables, so the catalog row is written only after the copy is
   complete.

``--rollback`` reverses a move while the Team still writes the core tables (before the runbook
drops that grant): portfolios first, then signals, it copies the rows the instances gained since
the move back into the core tables, removes the portfolio's catalog row with
``PortfolioDatasets.unregister`` and binds each signal to the table it now lives in, then sets
``series_storage = "markets"``. The instance rows stay.

Rows are copied, never recomputed: the signals come from live market-cap observations and
Universe memberships that change over time. Each copy is a ``BinanceSeriesCopy`` run on the
instance table, so MetaTables records the rows and their progress the same way the connector's
updaters do; a copy that fails part-way is resumed by running the command again. Calendar events
and interpolated prices are not copied: both are deterministic functions of the Markets calendar
and of this connector's bars, and the first run rebuilds them.

The command reads the core tables, so the person who runs it needs ``data_viewer`` on them, and
Writer on ``binance-connectors`` (a rollback writes the core tables, so it also needs Writer on
``mainsequence.markets``). It refuses a configuration with a pending or running Job run; run it
between scheduled runs. Without ``--execute`` it reads and counts everything and changes nothing.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

import pandas as pd

from metatables import BaseConfiguration, TimeIndexTableUpdater

EmitFn = Callable[[str], None]
ConfigurationKind = Literal["signal", "portfolio"]

__all__ = [
    "BinanceSeriesCopy",
    "SeriesCopyConfig",
    "SeriesCopyResult",
    "SeriesCutoverReport",
    "SeriesMove",
    "move_series",
]


class SeriesCopyConfig(BaseConfiguration):
    """One copy: the rows of ``keys`` in ``dimension`` of the source table."""

    source_table_uid: str
    dimension: str
    keys: list[str]


class BinanceSeriesCopy(TimeIndexTableUpdater):
    """Write one key's history from one instance of a contract into another.

    A move writes from a Markets core table into this connector's instance, a rollback the other
    way; the rows come unchanged, since both tables have the same contract. A second run only
    writes rows newer than the output table's latest observation of the key.
    """

    def __init__(
        self,
        config: SeriesCopyConfig,
        *,
        output_table: type[Any],
        hash_namespace: str | None = None,
    ) -> None:
        super().__init__(config=config, output_table=output_table, hash_namespace=hash_namespace)

    def dependencies(self) -> dict[str, Any]:
        return {}

    def update(self) -> pd.DataFrame:
        return read_series_rows(
            self.config.source_table_uid, dimension=self.config.dimension, keys=self.config.keys
        )


def read_series_rows(table_uid: str, *, dimension: str, keys: Iterable[str]) -> pd.DataFrame:
    """Every row of ``keys`` in a time-index table, indexed by the table's index names."""

    from metatables import TimeIndexTableRef

    frame = TimeIndexTableRef.from_uid(str(table_uid)).get_df_between_dates(
        dimension_filters={dimension: list(keys)}
    )
    return pd.DataFrame() if frame is None else frame


@dataclass(frozen=True)
class SeriesCopyResult:
    contract: str
    dimension: str
    key: str
    source_rows: int
    target_rows: int
    copied: bool

    @property
    def complete(self) -> bool:
        return self.source_rows == self.target_rows

    def summary(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "dimension": self.dimension,
            "key": self.key,
            "source_rows": self.source_rows,
            "target_rows": self.target_rows,
            "copied": self.copied,
            "complete": self.complete,
        }


def _json_state(value: Any) -> Any:
    dump = getattr(value, "model_dump", None)
    return dump(mode="json") if callable(dump) else value


@dataclass
class SeriesMove:
    kind: ConfigurationKind
    configuration_uid: str
    name: str
    copies: list[SeriesCopyResult] = field(default_factory=list)
    moved: bool = False
    catalog: Any = None
    skipped_reason: str | None = None

    def summary(self) -> dict[str, Any]:
        catalog = self.catalog
        if isinstance(catalog, list):
            catalog = [_json_state(item) for item in catalog]
        return {
            "kind": self.kind,
            "configuration_uid": self.configuration_uid,
            "name": self.name,
            "copies": [copy.summary() for copy in self.copies],
            "moved": self.moved,
            "catalog": _json_state(catalog),
            "skipped_reason": self.skipped_reason,
        }


@dataclass
class SeriesCutoverReport:
    dry_run: bool
    moves: list[SeriesMove] = field(default_factory=list)
    rollback: bool = False

    @property
    def pending(self) -> int:
        return sum(1 for move in self.moves if not move.moved)

    def summary(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "rollback": self.rollback,
            "moves": [move.summary() for move in self.moves],
            "moved": sum(1 for move in self.moves if move.moved),
            "pending": self.pending,
        }


def _emit(emit: EmitFn | None, line: str) -> None:
    if emit is not None:
        emit(line)


def _copy_key(
    *,
    contract: str,
    source_storage: type[Any],
    target_storage: type[Any],
    dimension: str,
    key: str,
    dry_run: bool,
    emit: EmitFn | None,
) -> SeriesCopyResult:
    """Copy one key's rows from ``source_storage`` into ``target_storage`` and count both sides."""

    from .series_storage import registered_time_index_meta_table

    source_uid = str(registered_time_index_meta_table(source_storage).uid)
    target_uid = str(registered_time_index_meta_table(target_storage).uid)
    source_rows = len(read_series_rows(source_uid, dimension=dimension, keys=[key]))
    copied = False
    if source_rows and not dry_run:
        copy = BinanceSeriesCopy(
            SeriesCopyConfig(source_table_uid=source_uid, dimension=dimension, keys=[key]),
            output_table=target_storage,
        )
        error, _frame = copy.run(update_tree=False)
        if error:
            raise RuntimeError(f"Copying {contract} rows of {dimension}={key} failed.")
        copied = True
    target_rows = len(read_series_rows(target_uid, dimension=dimension, keys=[key]))
    result = SeriesCopyResult(contract, dimension, key, source_rows, target_rows, copied)
    _emit(
        emit,
        f"{contract} {dimension}={key}: {source_rows:,} rows in "
        f"{source_storage.__table__.name}, {target_rows:,} in {target_storage.__table__.name}",
    )
    return result


def _active_runs(kind: ConfigurationKind, configuration_uids: list[str]) -> set[str]:
    from src.operations.portfolio_jobs import RUNNING_JOB_STATUSES, configuration_job_state

    if not configuration_uids:
        return set()
    state = configuration_job_state(kind, configuration_uids)
    return {
        uid for uid, run in state.latest_runs.items() if run.status in RUNNING_JOB_STATUSES
    }


def _move_signal(
    configuration: Any, *, dry_run: bool, emit: EmitFn | None
) -> SeriesMove:
    from msm_portfolios.time_index.signals.storage import SignalWeightsStorage

    from .configurations import get_signal_configuration, set_series_storage
    from .series_storage import SERIES_STORAGE_PROVIDER, provider_signal_weights_storage
    from .signal_execution import register_signal_series_catalog
    from .universe_market_cap_signal import build_universe_market_cap_signal

    move = SeriesMove("signal", str(configuration.uid), str(configuration.name))
    signal_uid = build_universe_market_cap_signal(configuration).signal_uid
    move.copies.append(
        _copy_key(
            contract="SignalWeightsTS",
            source_storage=SignalWeightsStorage,
            target_storage=provider_signal_weights_storage(),
            dimension="signal_uid",
            key=signal_uid,
            dry_run=dry_run,
            emit=emit,
        )
    )
    if dry_run or not all(copy.complete for copy in move.copies):
        return move
    set_series_storage("signal", configuration.uid, SERIES_STORAGE_PROVIDER)
    move.moved = True
    # A refused binding is reported, not raised: the signal Job binds again after each run.
    move.catalog = register_signal_series_catalog(
        get_signal_configuration(configuration.uid), signal_uid=signal_uid
    )
    return move


def _portfolio_holds_its_signal(configuration: Any, signal_configuration: Any) -> bool:
    """A USD-M portfolio over a plain Universe holds its own exposure signal."""

    return (
        getattr(configuration, "exposure_type", None) == "usdm_perpetual"
        and getattr(signal_configuration, "derived_universe_uid", None) is None
    )


def _portfolio_signal_uid(configuration: Any, signal_configuration: Any) -> str:
    """The signal a portfolio reads: its exposure signal, or its signal configuration's signal."""

    from .exposure_signal import build_portfolio_exposure_signal
    from .universe_market_cap_signal import build_universe_market_cap_signal

    source_signal_uid = build_universe_market_cap_signal(signal_configuration).signal_uid
    if not _portfolio_holds_its_signal(configuration, signal_configuration):
        return source_signal_uid
    return build_portfolio_exposure_signal(
        configuration,
        source_signal_uid=source_signal_uid,
        maximum_forward_fill_seconds=signal_configuration.maximum_forward_fill_seconds,
    ).signal_uid


def _portfolio_copies(configuration: Any, signal_configuration: Any) -> list[tuple[str, Any, Any, str, str]]:
    """``(contract, core storage, instance storage, dimension, key)`` of one portfolio."""

    from msm_portfolios.time_index.portfolios.storage import (
        PortfolioEventLedgerStorage,
        PortfolioRebalanceStateStorage,
        PortfoliosStorage,
        PortfolioWeightsStorage,
    )
    from msm_portfolios.time_index.signals.storage import SignalWeightsStorage

    from .execution import portfolio_unique_identifier
    from .series_storage import (
        provider_portfolio_event_ledger_storage,
        provider_portfolio_rebalance_state_storage,
        provider_portfolio_weights_storage,
        provider_portfolios_storage,
        provider_signal_weights_storage,
    )

    identifier = portfolio_unique_identifier(configuration.uid)
    copies: list[tuple[str, Any, Any, str, str]] = []
    if configuration.exposure_type == "usdm_perpetual":
        copies.append(
            (
                "PortfolioEventLedgerTS",
                PortfolioEventLedgerStorage,
                provider_portfolio_event_ledger_storage(),
                "portfolio_identifier",
                identifier,
            )
        )
        if _portfolio_holds_its_signal(configuration, signal_configuration):
            copies.append(
                (
                    "SignalWeightsTS",
                    SignalWeightsStorage,
                    provider_signal_weights_storage(),
                    "signal_uid",
                    _portfolio_signal_uid(configuration, signal_configuration),
                )
            )
        return copies
    for contract, core_storage, instance_storage in (
        (
            "PortfolioRebalanceStateTS",
            PortfolioRebalanceStateStorage,
            provider_portfolio_rebalance_state_storage(),
        ),
        ("PortfolioWeightsTS", PortfolioWeightsStorage, provider_portfolio_weights_storage()),
        ("PortfoliosTS", PortfoliosStorage, provider_portfolios_storage()),
    ):
        copies.append((contract, core_storage, instance_storage, "portfolio_identifier", identifier))
    return copies


def _move_portfolio(
    configuration: Any,
    *,
    signal_configuration: Any,
    dry_run: bool,
    emit: EmitFn | None,
) -> SeriesMove:
    from .configurations import get_portfolio_configuration, set_series_storage
    from .series_storage import SERIES_STORAGE_PROVIDER, register_portfolio_series

    move = SeriesMove("portfolio", str(configuration.uid), str(configuration.name))
    for contract, core_storage, instance_storage, dimension, key in _portfolio_copies(
        configuration, signal_configuration
    ):
        move.copies.append(
            _copy_key(
                contract=contract,
                source_storage=core_storage,
                target_storage=instance_storage,
                dimension=dimension,
                key=key,
                dry_run=dry_run,
                emit=emit,
            )
        )
    if dry_run or not all(copy.complete for copy in move.copies):
        return move
    set_series_storage("portfolio", configuration.uid, SERIES_STORAGE_PROVIDER)
    move.moved = True
    if configuration.portfolio_uid is not None:
        # The catalog row comes last: until it exists Markets keeps reading the core tables.
        moved_configuration = get_portfolio_configuration(configuration.uid)
        move.catalog = register_portfolio_series(
            moved_configuration,
            signal_configuration,
            portfolio_uid=configuration.portfolio_uid,
            signal_uid=_portfolio_signal_uid(configuration, signal_configuration),
        )
    return move


def _roll_back_signal(
    configuration: Any, *, dry_run: bool, emit: EmitFn | None
) -> SeriesMove:
    """Copy a signal's new rows back to the core table, bind it there, then switch to ``markets``."""

    from msm_portfolios.time_index.signals.storage import SignalWeightsStorage

    from .configurations import set_series_storage
    from .series_storage import (
        SERIES_STORAGE_MARKETS,
        bind_signal_series,
        provider_signal_weights_storage,
    )
    from .universe_market_cap_signal import build_universe_market_cap_signal

    move = SeriesMove("signal", str(configuration.uid), str(configuration.name))
    signal_uid = build_universe_market_cap_signal(configuration).signal_uid
    move.copies.append(
        _copy_key(
            contract="SignalWeightsTS",
            source_storage=provider_signal_weights_storage(),
            target_storage=SignalWeightsStorage,
            dimension="signal_uid",
            key=signal_uid,
            dry_run=dry_run,
            emit=emit,
        )
    )
    if dry_run or not all(copy.complete for copy in move.copies):
        return move
    move.catalog = bind_signal_series(signal_uid, SignalWeightsStorage)
    set_series_storage("signal", configuration.uid, SERIES_STORAGE_MARKETS)
    move.moved = True
    return move


def _roll_back_portfolio(
    configuration: Any,
    *,
    signal_configuration: Any,
    dry_run: bool,
    emit: EmitFn | None,
) -> SeriesMove:
    """Copy a portfolio's new rows back, remove its catalog row, then switch to ``markets``.

    ``PortfolioDatasets.unregister`` also unbinds the signal its Portfolio row names. The signal
    is then bound to where it lives: the core table for an exposure signal the portfolio holds
    (rolled back with it), this connector's instance for a signal configuration still there.
    """

    from msm_portfolios.api.datasets import PortfolioDatasets
    from msm_portfolios.time_index.signals.storage import SignalWeightsStorage

    from .configurations import set_series_storage
    from .series_storage import (
        SERIES_STORAGE_MARKETS,
        bind_signal_series,
        signal_weights_table,
    )

    move = SeriesMove("portfolio", str(configuration.uid), str(configuration.name))
    for contract, core_storage, instance_storage, dimension, key in _portfolio_copies(
        configuration, signal_configuration
    ):
        move.copies.append(
            _copy_key(
                contract=contract,
                source_storage=instance_storage,
                target_storage=core_storage,
                dimension=dimension,
                key=key,
                dry_run=dry_run,
                emit=emit,
            )
        )
    if dry_run or not all(copy.complete for copy in move.copies):
        return move
    if configuration.portfolio_uid is not None:
        # The catalog row goes first: from then on Markets reads the core tables, which now hold
        # every row the instances gained since the move.
        catalog: list[Any] = [PortfolioDatasets.unregister(portfolio_uid=configuration.portfolio_uid)]
        signal_uid = _portfolio_signal_uid(configuration, signal_configuration)
        if _portfolio_holds_its_signal(configuration, signal_configuration):
            catalog.append(bind_signal_series(signal_uid, SignalWeightsStorage))
        else:
            signal_table = signal_weights_table(signal_configuration)
            if signal_table is not None:
                catalog.append(bind_signal_series(signal_uid, signal_table))
        move.catalog = catalog
    set_series_storage("portfolio", configuration.uid, SERIES_STORAGE_MARKETS)
    move.moved = True
    return move


def move_series(
    *,
    signal_configuration_uids: Iterable[str] | None = None,
    portfolio_configuration_uids: Iterable[str] | None = None,
    dry_run: bool = True,
    rollback: bool = False,
    emit: EmitFn | None = print,
) -> SeriesCutoverReport:
    """Move the selected (default: every) configuration still on core tables to the instances.

    Signals move first, so a portfolio's signal is in place before its catalog row names it.
    With ``rollback`` the selected (default: every) configuration on the instances moves back,
    portfolios first, so no catalog row names a signal that has left its instance.
    """

    from src.assets.msm_runtime import create_portfolio_markets_runtime

    from .configurations import (
        BinanceMarketCapPortfolioConfiguration,
        BinanceMarketCapSignalConfiguration,
        signal_configurations_by_uids,
    )
    from .series_storage import (
        SERIES_STORAGE_MARKETS,
        SERIES_STORAGE_PROVIDER,
        series_storage_of,
    )

    create_portfolio_markets_runtime()
    report = SeriesCutoverReport(dry_run=dry_run, rollback=rollback)
    started = dt.datetime.now(dt.UTC)
    _emit(
        emit,
        f"series {'rollback' if rollback else 'cutover'} started at {started.isoformat()} "
        f"(dry_run={dry_run})",
    )
    leaving = SERIES_STORAGE_PROVIDER if rollback else SERIES_STORAGE_MARKETS

    def selected(rows: list[Any], uids: Iterable[str] | None) -> list[Any]:
        wanted = None if uids is None else {str(uid) for uid in uids}
        return [
            row
            for row in rows
            if series_storage_of(row) == leaving
            and (wanted is None or str(row.uid) in wanted)
        ]

    from src.markets_api import filter_rows

    signals = selected(
        filter_rows(BinanceMarketCapSignalConfiguration, page_size=500, order_by="name"),
        signal_configuration_uids,
    )
    portfolios = selected(
        filter_rows(BinanceMarketCapPortfolioConfiguration, page_size=500, order_by="name"),
        portfolio_configuration_uids,
    )
    running_signals = _active_runs("signal", [str(row.uid) for row in signals])
    running_portfolios = _active_runs("portfolio", [str(row.uid) for row in portfolios])

    def skipped(kind: ConfigurationKind, configuration: Any) -> SeriesMove:
        return SeriesMove(
            kind,
            str(configuration.uid),
            str(configuration.name),
            skipped_reason="a Job run is pending or running",
        )

    def move_signals() -> None:
        handler = _roll_back_signal if rollback else _move_signal
        for configuration in signals:
            if str(configuration.uid) in running_signals:
                report.moves.append(skipped("signal", configuration))
                continue
            report.moves.append(handler(configuration, dry_run=dry_run, emit=emit))

    def move_portfolios() -> None:
        handler = _roll_back_portfolio if rollback else _move_portfolio
        signal_rows = signal_configurations_by_uids(
            [row.signal_configuration_uid for row in portfolios]
        )
        for configuration in portfolios:
            if str(configuration.uid) in running_portfolios:
                report.moves.append(skipped("portfolio", configuration))
                continue
            report.moves.append(
                handler(
                    configuration,
                    signal_configuration=signal_rows[str(configuration.signal_configuration_uid)],
                    dry_run=dry_run,
                    emit=emit,
                )
            )

    if rollback:
        move_portfolios()
        move_signals()
    else:
        move_signals()
        move_portfolios()
    return report
