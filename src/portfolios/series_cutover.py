"""One-off move of signal and portfolio history into this connector's instances (ms-markets ADR 0047).

Configurations created before revision 0019 keep ``series_storage = "markets"``: their signal
weights, portfolio values, weights, rebalance state and USD-M ledger sit in the ms-markets core
tables, and their runs keep writing there. ``binance-connectors portfolio move-series`` moves them:

1. For each signal configuration on ``markets``: copy its signal-weights rows from the core table
   into ``binance_connectors__signalweightsts__main``, check that both hold the same rows, then
   set ``series_storage = "provider"``.
2. For each portfolio configuration on ``markets``: copy its values, weights, rebalance state and
   event ledger (and, for a USD-M portfolio over a plain Universe, its exposure signal) the same
   way, set ``series_storage = "provider"``, then register its instances in the Markets portfolio
   catalog with ``PortfolioDatasets.register``. Until that row exists, Markets reads the core
   tables, so the catalog row is written only after the copy is complete.

Rows are copied, never recomputed: the signals come from live market-cap observations and
Universe memberships that change over time. Each copy is a ``BinanceSeriesCopy`` run on the
instance table, so MetaTables records the rows and their progress the same way the connector's
updaters do; a copy that fails part-way is resumed by running the command again. Calendar events
and interpolated prices are not copied: both are deterministic functions of the Markets calendar
and of this connector's bars, and the first run rebuilds them.

The command reads the core tables, so the person who runs it needs ``data_viewer`` on them, and
Writer on ``binance-connectors``. It refuses a configuration with a pending or running Job run;
run it between scheduled runs. Without ``--execute`` it reads and counts everything and changes
nothing.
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
    """Write one key's history from a Markets core table into this connector's instance.

    The output table is the instance; the rows come unchanged from the core table, which has the
    same contract. A second run only writes rows newer than the instance's latest observation.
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
        dump = getattr(catalog, "model_dump", None)
        return {
            "kind": self.kind,
            "configuration_uid": self.configuration_uid,
            "name": self.name,
            "copies": [copy.summary() for copy in self.copies],
            "moved": self.moved,
            "catalog": dump(mode="json") if callable(dump) else catalog,
            "skipped_reason": self.skipped_reason,
        }


@dataclass
class SeriesCutoverReport:
    dry_run: bool
    moves: list[SeriesMove] = field(default_factory=list)

    @property
    def pending(self) -> int:
        return sum(1 for move in self.moves if not move.moved)

    def summary(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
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
    core_storage: type[Any],
    instance_storage: type[Any],
    dimension: str,
    key: str,
    dry_run: bool,
    emit: EmitFn | None,
) -> SeriesCopyResult:
    """Copy one key's rows from the core table into the instance and count both sides."""

    from .series_storage import registered_time_index_meta_table

    source_uid = str(registered_time_index_meta_table(core_storage).uid)
    target_uid = str(registered_time_index_meta_table(instance_storage).uid)
    source_rows = len(read_series_rows(source_uid, dimension=dimension, keys=[key]))
    copied = False
    if source_rows and not dry_run:
        copy = BinanceSeriesCopy(
            SeriesCopyConfig(source_table_uid=source_uid, dimension=dimension, keys=[key]),
            output_table=instance_storage,
        )
        error, _frame = copy.run(update_tree=False)
        if error:
            raise RuntimeError(f"Copying {contract} rows of {dimension}={key} failed.")
        copied = True
    target_rows = len(read_series_rows(target_uid, dimension=dimension, keys=[key]))
    result = SeriesCopyResult(contract, dimension, key, source_rows, target_rows, copied)
    _emit(
        emit,
        f"{contract} {dimension}={key}: {source_rows:,} core rows, {target_rows:,} instance rows",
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

    from .configurations import set_series_storage
    from .series_storage import SERIES_STORAGE_PROVIDER, provider_signal_weights_storage
    from .universe_market_cap_signal import build_universe_market_cap_signal

    move = SeriesMove("signal", str(configuration.uid), str(configuration.name))
    signal_uid = build_universe_market_cap_signal(configuration).signal_uid
    move.copies.append(
        _copy_key(
            contract="SignalWeightsTS",
            core_storage=SignalWeightsStorage,
            instance_storage=provider_signal_weights_storage(),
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
    return move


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
    from .exposure_signal import build_portfolio_exposure_signal
    from .series_storage import (
        provider_portfolio_event_ledger_storage,
        provider_portfolio_rebalance_state_storage,
        provider_portfolio_weights_storage,
        provider_portfolios_storage,
        provider_signal_weights_storage,
    )
    from .universe_market_cap_signal import build_universe_market_cap_signal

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
        if getattr(signal_configuration, "derived_universe_uid", None) is None:
            exposure_signal_uid = build_portfolio_exposure_signal(
                configuration,
                source_signal_uid=build_universe_market_cap_signal(signal_configuration).signal_uid,
                maximum_forward_fill_seconds=signal_configuration.maximum_forward_fill_seconds,
            ).signal_uid
            copies.append(
                (
                    "SignalWeightsTS",
                    SignalWeightsStorage,
                    provider_signal_weights_storage(),
                    "signal_uid",
                    exposure_signal_uid,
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
                core_storage=core_storage,
                instance_storage=instance_storage,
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
        )
    return move


def move_series(
    *,
    signal_configuration_uids: Iterable[str] | None = None,
    portfolio_configuration_uids: Iterable[str] | None = None,
    dry_run: bool = True,
    emit: EmitFn | None = print,
) -> SeriesCutoverReport:
    """Move the selected (default: every) configuration still on core tables to the instances.

    Signals move first, so a portfolio's signal is in place before its catalog row names it.
    """

    from src.assets.msm_runtime import create_portfolio_markets_runtime

    from .configurations import (
        BinanceMarketCapPortfolioConfiguration,
        BinanceMarketCapSignalConfiguration,
        signal_configurations_by_uids,
    )
    from .series_storage import SERIES_STORAGE_MARKETS, series_storage_of

    create_portfolio_markets_runtime()
    report = SeriesCutoverReport(dry_run=dry_run)
    started = dt.datetime.now(dt.UTC)
    _emit(emit, f"series cutover started at {started.isoformat()} (dry_run={dry_run})")

    def selected(rows: list[Any], uids: Iterable[str] | None) -> list[Any]:
        wanted = None if uids is None else {str(uid) for uid in uids}
        return [
            row
            for row in rows
            if series_storage_of(row) == SERIES_STORAGE_MARKETS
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

    for configuration in signals:
        if str(configuration.uid) in running_signals:
            report.moves.append(
                SeriesMove(
                    "signal",
                    str(configuration.uid),
                    str(configuration.name),
                    skipped_reason="a Job run is pending or running",
                )
            )
            continue
        report.moves.append(_move_signal(configuration, dry_run=dry_run, emit=emit))

    signal_rows = signal_configurations_by_uids(
        [row.signal_configuration_uid for row in portfolios]
    )
    for configuration in portfolios:
        if str(configuration.uid) in running_portfolios:
            report.moves.append(
                SeriesMove(
                    "portfolio",
                    str(configuration.uid),
                    str(configuration.name),
                    skipped_reason="a Job run is pending or running",
                )
            )
            continue
        report.moves.append(
            _move_portfolio(
                configuration,
                signal_configuration=signal_rows[str(configuration.signal_configuration_uid)],
                dry_run=dry_run,
                emit=emit,
            )
        )
    return report
