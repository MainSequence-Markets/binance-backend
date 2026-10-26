"""One-off move of signal and portfolio history into this connector's instances (ms-markets ADR 0047).

Releases before this one wrote the signal weights, portfolio values, weights, rebalance state and
USD-M ledger of every configuration into the ms-markets core tables; this release writes and reads
only ``binance_connectors__<contract>__main``. ``binance-connectors portfolio move-series`` copies
that history once, with the shared ms-markets moves (``msm_portfolios.services.series_moves``, run
by ``msm.storage_copies.run_series_moves``). This module only builds them:

- one ``SignalSeriesMove`` per signal configuration, into
  ``binance_connectors__signalweightsts__main``;
- one ``PortfolioSeriesMove`` per portfolio configuration that has run: rebalance state, weights
  and values of a spot portfolio; values, the event ledger and, over a plain Universe, the
  exposure signal the portfolio holds, of a USD-M portfolio.

ms-markets fixes the order. A move copies only the rows the instance lacks, checks every key (an
incomplete copy changes nothing in Markets), refuses a signal without a ``SignalMetadata`` row,
binds the moved signals with ``PortfolioDatasets.register_signal`` and writes the portfolio
catalog row last with ``PortfolioDatasets.register``. Signals move before portfolios. A rollback
(``--rollback``) runs portfolios first: it copies the rows the instances gained back into the core
tables, removes the catalog row and clears the moved signals' bindings. The instance rows stay.
The moves are the only code of this connector that reads or writes a core table: the core
storages are ms-markets' defaults of the shared moves, never named here.

Rows are copied, never recomputed: the signals come from live market-cap observations and
Universe memberships that change over time. Calendar events and interpolated prices are not
copied: both are deterministic functions of the Markets calendar and of this connector's bars,
and the first run rebuilds them.

The move runs once per Environment while the schedules are held, after the migration Job created
the instances; re-running it copies only the gaps. A configuration with a pending or running Job
run is skipped and reported; a portfolio that never ran has nothing to move. A rollback is: hold
the schedules, deploy the previous release, run ``move-series --rollback --execute`` from a
checkout of this release, resume. The person who runs it needs ``data_viewer`` on the tables read,
Writer on ``binance-connectors`` (and on ``mainsequence.markets`` for a rollback), and the
write-policy resource ``portfolio-datasets``. Without ``--execute`` it only counts.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

logger = logging.getLogger(__name__)

EmitFn = Callable[[str], None]
ConfigurationKind = Literal["signal", "portfolio"]
SKIPPED_ACTIVE_RUN = "a Job run is pending or running"
SKIPPED_NEVER_RAN = "the portfolio has not run: no history to move"

__all__ = [
    "SeriesCutoverReport",
    "SkippedConfiguration",
    "move_series",
    "portfolio_series_move",
    "select_series_moves",
    "series_moves",
    "signal_series_move",
]


@dataclass(frozen=True)
class SkippedConfiguration:
    kind: ConfigurationKind
    configuration_uid: str
    name: str
    reason: str = SKIPPED_ACTIVE_RUN

    @property
    def pending(self) -> bool:
        """A refused configuration still has history to move; one that never ran has none."""

        return self.reason != SKIPPED_NEVER_RAN

    def summary(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "configuration_uid": self.configuration_uid,
            "name": self.name,
            "status": "skipped",
            "detail": self.reason,
        }


@dataclass
class SeriesCutoverReport:
    """``run_series_moves``' results plus the configurations left out."""

    dry_run: bool
    rollback: bool = False
    results: list[Any] = field(default_factory=list)
    skipped: list[SkippedConfiguration] = field(default_factory=list)

    @property
    def done_status(self) -> str:
        if self.dry_run:
            return "planned"
        return "rolled_back" if self.rollback else "moved"

    @property
    def moved(self) -> int:
        return sum(1 for result in self.results if result.status == self.done_status)

    @property
    def pending(self) -> int:
        unfinished = len(self.results) - self.moved
        return unfinished + sum(1 for item in self.skipped if item.pending)

    def summary(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "rollback": self.rollback,
            "moves": [
                *(result.summary() for result in self.results),
                *(skipped.summary() for skipped in self.skipped),
            ],
            "moved": self.moved,
            "pending": self.pending,
        }


def _label(configuration: Any) -> str:
    return f"{configuration.name} ({configuration.uid})"


def _portfolio_holds_its_signal(configuration: Any, signal_configuration: Any) -> bool:
    """A USD-M portfolio over a plain Universe holds its own exposure signal."""

    return (
        getattr(configuration, "exposure_type", None) == "usdm_perpetual"
        and getattr(signal_configuration, "derived_universe_uid", None) is None
    )


def _exposure_signal_uid(configuration: Any, signal_configuration: Any) -> str:
    from .exposure_signal import build_portfolio_exposure_signal
    from .universe_market_cap_signal import build_universe_market_cap_signal

    return build_portfolio_exposure_signal(
        configuration,
        source_signal_uid=build_universe_market_cap_signal(signal_configuration).signal_uid,
        maximum_forward_fill_seconds=signal_configuration.maximum_forward_fill_seconds,
    ).signal_uid


def signal_series_move(configuration: Any) -> Any:
    """The shared move of one signal configuration's weights into the signal instance."""

    from msm_portfolios.services.series_moves import SignalSeriesMove

    from .series_instances import provider_signal_weights_storage
    from .universe_market_cap_signal import build_universe_market_cap_signal

    return SignalSeriesMove(
        [build_universe_market_cap_signal(configuration).signal_uid],
        provider_signal_weights_storage(),
        label=_label(configuration),
    )


def portfolio_series_move(configuration: Any, signal_configuration: Any) -> Any:
    """The shared move of one portfolio configuration's series into this connector's instances.

    A spot portfolio moves its rebalance state, weights and values. A USD-M portfolio moves its
    values slot (the engine writes none, but the catalog row names it), its event ledger and,
    over a plain Universe, the exposure signal it holds. The signal of a signal configuration
    moves with that configuration's own ``SignalSeriesMove``.
    """

    from msm_portfolios.services.series_moves import PortfolioSeriesMove, PortfolioSeriesTables

    from .execution import portfolio_unique_identifier
    from .series_instances import portfolio_series_tables

    tables = portfolio_series_tables()
    signal_uids: list[str] = []
    if configuration.exposure_type == "usdm_perpetual":
        holds_signal = _portfolio_holds_its_signal(configuration, signal_configuration)
        instances = PortfolioSeriesTables(
            values=tables.values,
            event_ledger=tables.event_ledger,
            signal_weights=tables.signal_weights if holds_signal else None,
        )
        if holds_signal:
            signal_uids.append(_exposure_signal_uid(configuration, signal_configuration))
    else:
        instances = PortfolioSeriesTables(
            values=tables.values,
            weights=tables.weights,
            rebalance_state=tables.rebalance_state,
        )
    return PortfolioSeriesMove(
        portfolio_unique_identifier(configuration.uid),
        instances,
        portfolio_uid=configuration.portfolio_uid,
        signal_uids=signal_uids,
        label=_label(configuration),
    )


def _active_runs(kind: ConfigurationKind, configuration_uids: list[str]) -> set[str]:
    from src.operations.portfolio_jobs import RUNNING_JOB_STATUSES, configuration_job_state

    if not configuration_uids:
        return set()
    state = configuration_job_state(kind, configuration_uids)
    return {
        uid for uid, run in state.latest_runs.items() if run.status in RUNNING_JOB_STATUSES
    }


def select_series_moves() -> tuple[list[Any], list[SkippedConfiguration]]:
    """The moves of every configuration, and the configurations left out.

    A configuration with a pending or running Job run is refused; a portfolio that never ran has
    no history and no Portfolio row, so it has nothing to move. The same moves serve a move and a
    rollback.
    """

    from src.markets_api import filter_rows

    from .configurations import (
        BinanceMarketCapPortfolioConfiguration,
        BinanceMarketCapSignalConfiguration,
        signal_configurations_by_uids,
    )

    signals = filter_rows(BinanceMarketCapSignalConfiguration, page_size=500, order_by="name")
    portfolios = filter_rows(
        BinanceMarketCapPortfolioConfiguration, page_size=500, order_by="name"
    )
    moves: list[Any] = []
    skipped: list[SkippedConfiguration] = []
    running = _active_runs("signal", [str(row.uid) for row in signals])
    for configuration in signals:
        if str(configuration.uid) in running:
            skipped.append(
                SkippedConfiguration("signal", str(configuration.uid), str(configuration.name))
            )
            continue
        moves.append(signal_series_move(configuration))
    running = _active_runs("portfolio", [str(row.uid) for row in portfolios])
    signal_rows = signal_configurations_by_uids(
        [row.signal_configuration_uid for row in portfolios]
    )
    for configuration in portfolios:
        uid, name = str(configuration.uid), str(configuration.name)
        if uid in running:
            skipped.append(SkippedConfiguration("portfolio", uid, name))
            continue
        if configuration.portfolio_uid is None:
            skipped.append(SkippedConfiguration("portfolio", uid, name, SKIPPED_NEVER_RAN))
            continue
        moves.append(
            portfolio_series_move(
                configuration, signal_rows[str(configuration.signal_configuration_uid)]
            )
        )
    return moves, skipped


def series_moves() -> list[Any]:
    """``msm series move|rollback src.portfolios.series_cutover:series_moves``.

    The moves of every configuration, for both directions. A configuration left out is logged:
    ``msm`` reports only the moves it runs.
    """

    from src.assets.msm_runtime import create_portfolio_markets_runtime

    create_portfolio_markets_runtime()
    moves, skipped = select_series_moves()
    for item in skipped:
        logger.warning(
            "Skipping %s %s (%s): %s", item.kind, item.name, item.configuration_uid, item.reason
        )
    return moves


def move_series(
    *,
    dry_run: bool = True,
    rollback: bool = False,
    emit: EmitFn | None = print,
) -> SeriesCutoverReport:
    """Move every configuration's history into the instances, or back with ``rollback``."""

    from msm.storage_copies import run_series_moves

    from src.assets.msm_runtime import create_portfolio_markets_runtime

    create_portfolio_markets_runtime()
    started = dt.datetime.now(dt.UTC)
    if emit is not None:
        emit(
            f"series {'rollback' if rollback else 'move'} started at {started.isoformat()} "
            f"(dry_run={dry_run})"
        )
    moves, skipped = select_series_moves()
    if emit is not None:
        for item in skipped:
            emit(f"{item.kind} {item.name} ({item.configuration_uid}): skipped, {item.reason}")
    shared = run_series_moves(moves, rollback=rollback, dry_run=dry_run, emit=emit)
    return SeriesCutoverReport(
        dry_run=dry_run, rollback=rollback, results=list(shared.results), skipped=skipped
    )
