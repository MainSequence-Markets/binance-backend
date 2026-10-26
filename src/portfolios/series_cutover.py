"""One-off move of signal and portfolio history into this connector's instances (ms-markets ADR 0047).

Configurations created before revision 0019 keep ``series_storage = "markets"``: their signal
weights, portfolio values, weights, rebalance state and USD-M ledger sit in the ms-markets core
tables, and their runs keep writing there. ``binance-connectors portfolio move-series`` moves them
with the shared ms-markets moves (``msm_portfolios.services.series_moves``, run by
``msm.storage_copies.run_series_moves``); this module only decides what moves:

- one ``SignalSeriesMove`` per signal configuration, into
  ``binance_connectors__signalweightsts__main``;
- one ``PortfolioSeriesMove`` per portfolio configuration: rebalance state, weights and values of
  a spot portfolio; the event ledger (and, over a plain Universe, the exposure signal the portfolio
  holds) of a USD-M portfolio.

ms-markets fixes the order. A move copies only the rows the instance lacks, checks every key (an
incomplete copy changes nothing), calls back here to set ``series_storage = "provider"``, binds the
moved signals with ``PortfolioDatasets.register_signal`` and writes the portfolio catalog row last
with ``PortfolioDatasets.register``. Signals move before portfolios. ``--rollback`` runs portfolios
first: it copies the rows the instances gained back into the core tables, removes the catalog row
(``unregister``), clears the moved signals' bindings (``unregister_signal``), then sets
``series_storage = "markets"``. The instance rows stay.

Rows are copied, never recomputed: the signals come from live market-cap observations and
Universe memberships that change over time. Calendar events and interpolated prices are not
copied: both are deterministic functions of the Markets calendar and of this connector's bars,
and the first run rebuilds them.

What stays here is Binance's: selection by ``series_storage`` and refusing a configuration with a
pending or running Job run (reported as skipped). ``series_moves`` and ``series_rollbacks`` return
the same moves for ``msm series move|rollback``.

The command reads the core tables, so the person who runs it needs ``data_viewer`` on them, Writer
on ``binance-connectors`` and the write-policy resource ``portfolio-datasets`` (a rollback writes
the core tables, so it also needs Writer on ``mainsequence.markets``). Run it between scheduled
runs. Without ``--execute`` it reads and counts everything and changes nothing.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

logger = logging.getLogger(__name__)

EmitFn = Callable[[str], None]
ConfigurationKind = Literal["signal", "portfolio"]
SKIPPED_ACTIVE_RUN = "a Job run is pending or running"

__all__ = [
    "SeriesCutoverReport",
    "SkippedConfiguration",
    "move_series",
    "portfolio_series_move",
    "select_series_moves",
    "series_moves",
    "series_rollbacks",
    "signal_series_move",
]


@dataclass(frozen=True)
class SkippedConfiguration:
    kind: ConfigurationKind
    configuration_uid: str
    name: str
    reason: str = SKIPPED_ACTIVE_RUN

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
    """``run_series_moves``' results plus the configurations refused for an active Job run."""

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
        return len(self.results) + len(self.skipped) - self.moved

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


def _switch(kind: ConfigurationKind, configuration_uid: Any, storage: str) -> Callable[[], Any]:
    def switch() -> Any:
        from .configurations import set_series_storage

        return set_series_storage(kind, configuration_uid, storage)

    return switch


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

    from .series_storage import (
        SERIES_STORAGE_MARKETS,
        SERIES_STORAGE_PROVIDER,
        provider_signal_weights_storage,
    )
    from .universe_market_cap_signal import build_universe_market_cap_signal

    return SignalSeriesMove(
        [build_universe_market_cap_signal(configuration).signal_uid],
        provider_signal_weights_storage(),
        label=_label(configuration),
        on_copied=_switch("signal", configuration.uid, SERIES_STORAGE_PROVIDER),
        on_rolled_back=_switch("signal", configuration.uid, SERIES_STORAGE_MARKETS),
    )


def portfolio_series_move(configuration: Any, signal_configuration: Any) -> Any:
    """The shared move of one portfolio configuration's series into this connector's instances.

    A spot portfolio moves its rebalance state, weights and values. A USD-M portfolio moves its
    event ledger, its values slot (the engine writes none, but the catalog row its Job registers
    names it) and, over a plain Universe, the exposure signal it holds. The signal of a signal
    configuration moves with that configuration's own ``SignalSeriesMove``.
    """

    from msm_portfolios.services.series_moves import PortfolioSeriesMove, PortfolioSeriesTables

    from .execution import portfolio_unique_identifier
    from .series_storage import (
        SERIES_STORAGE_MARKETS,
        SERIES_STORAGE_PROVIDER,
        provider_portfolio_event_ledger_storage,
        provider_portfolio_rebalance_state_storage,
        provider_portfolio_weights_storage,
        provider_portfolios_storage,
        provider_signal_weights_storage,
    )

    signal_uids: list[str] = []
    if configuration.exposure_type == "usdm_perpetual":
        holds_signal = _portfolio_holds_its_signal(configuration, signal_configuration)
        instances = PortfolioSeriesTables(
            values=provider_portfolios_storage(),
            event_ledger=provider_portfolio_event_ledger_storage(),
            signal_weights=provider_signal_weights_storage() if holds_signal else None,
        )
        if holds_signal:
            signal_uids.append(_exposure_signal_uid(configuration, signal_configuration))
    else:
        instances = PortfolioSeriesTables(
            values=provider_portfolios_storage(),
            weights=provider_portfolio_weights_storage(),
            rebalance_state=provider_portfolio_rebalance_state_storage(),
        )
    switch_back = _switch("portfolio", configuration.uid, SERIES_STORAGE_MARKETS)

    def on_rolled_back() -> Any:
        switch_back()
        return _rebind_signal_left_in_instance(configuration, signal_configuration)

    return PortfolioSeriesMove(
        portfolio_unique_identifier(configuration.uid),
        instances,
        portfolio_uid=configuration.portfolio_uid,
        signal_uids=signal_uids,
        label=_label(configuration),
        on_copied=_switch("portfolio", configuration.uid, SERIES_STORAGE_PROVIDER),
        on_rolled_back=on_rolled_back,
    )


def _rebind_signal_left_in_instance(configuration: Any, signal_configuration: Any) -> Any | None:
    """Bind again a signal that stays in the instance after its portfolio rolled back.

    ``PortfolioDatasets.unregister`` clears the binding of the signal the Portfolio row names when
    the catalog row named the same table. A signal configuration that still writes the instance
    keeps its binding this way; if it rolls back later in the same run, its own rollback clears
    it. Without this the signal Job would restore the binding only after its next run. A refusal
    is logged, not raised: the portfolio has rolled back by then.
    """

    if configuration.portfolio_uid is None or _portfolio_holds_its_signal(
        configuration, signal_configuration
    ):
        return None
    from .signal_execution import register_signal_series_catalog
    from .universe_market_cap_signal import build_universe_market_cap_signal

    return register_signal_series_catalog(
        signal_configuration,
        signal_uid=build_universe_market_cap_signal(signal_configuration).signal_uid,
    )


def _active_runs(kind: ConfigurationKind, configuration_uids: list[str]) -> set[str]:
    from src.operations.portfolio_jobs import RUNNING_JOB_STATUSES, configuration_job_state

    if not configuration_uids:
        return set()
    state = configuration_job_state(kind, configuration_uids)
    return {
        uid for uid, run in state.latest_runs.items() if run.status in RUNNING_JOB_STATUSES
    }


def select_series_moves(
    *,
    rollback: bool = False,
    signal_configuration_uids: Iterable[str] | None = None,
    portfolio_configuration_uids: Iterable[str] | None = None,
) -> tuple[list[Any], list[SkippedConfiguration]]:
    """The moves of the selected (default: every) configuration still on the side it leaves.

    A move leaves the core tables (``markets``), a rollback leaves the instances (``provider``).
    A configuration with a pending or running Job run is left out and returned as skipped.
    """

    from src.markets_api import filter_rows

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

    leaving = SERIES_STORAGE_PROVIDER if rollback else SERIES_STORAGE_MARKETS

    def selected(rows: list[Any], uids: Iterable[str] | None) -> list[Any]:
        wanted = None if uids is None else {str(uid) for uid in uids}
        return [
            row
            for row in rows
            if series_storage_of(row) == leaving and (wanted is None or str(row.uid) in wanted)
        ]

    signals = selected(
        filter_rows(BinanceMarketCapSignalConfiguration, page_size=500, order_by="name"),
        signal_configuration_uids,
    )
    portfolios = selected(
        filter_rows(BinanceMarketCapPortfolioConfiguration, page_size=500, order_by="name"),
        portfolio_configuration_uids,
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
        if str(configuration.uid) in running:
            skipped.append(
                SkippedConfiguration("portfolio", str(configuration.uid), str(configuration.name))
            )
            continue
        moves.append(
            portfolio_series_move(
                configuration, signal_rows[str(configuration.signal_configuration_uid)]
            )
        )
    return moves, skipped


def _selected_for_msm(*, rollback: bool) -> list[Any]:
    from src.assets.msm_runtime import create_portfolio_markets_runtime

    create_portfolio_markets_runtime()
    moves, skipped = select_series_moves(rollback=rollback)
    for item in skipped:
        logger.warning(
            "Skipping %s %s (%s): %s", item.kind, item.name, item.configuration_uid, item.reason
        )
    return moves


def series_moves() -> list[Any]:
    """``msm series move src.portfolios.series_cutover:series_moves``: every one on core tables."""

    return _selected_for_msm(rollback=False)


def series_rollbacks() -> list[Any]:
    """``msm series rollback src.portfolios.series_cutover:series_rollbacks``: every moved one."""

    return _selected_for_msm(rollback=True)


def move_series(
    *,
    signal_configuration_uids: Iterable[str] | None = None,
    portfolio_configuration_uids: Iterable[str] | None = None,
    dry_run: bool = True,
    rollback: bool = False,
    emit: EmitFn | None = print,
) -> SeriesCutoverReport:
    """Move the selected configurations to the instances, or back with ``rollback``."""

    from msm.storage_copies import run_series_moves

    from src.assets.msm_runtime import create_portfolio_markets_runtime

    create_portfolio_markets_runtime()
    started = dt.datetime.now(dt.UTC)
    if emit is not None:
        emit(
            f"series {'rollback' if rollback else 'cutover'} started at {started.isoformat()} "
            f"(dry_run={dry_run})"
        )
    moves, skipped = select_series_moves(
        rollback=rollback,
        signal_configuration_uids=signal_configuration_uids,
        portfolio_configuration_uids=portfolio_configuration_uids,
    )
    if emit is not None:
        for item in skipped:
            emit(f"{item.kind} {item.name} ({item.configuration_uid}): skipped, {item.reason}")
    shared = run_series_moves(moves, rollback=rollback, dry_run=dry_run, emit=emit)
    return SeriesCutoverReport(
        dry_run=dry_run, rollback=rollback, results=list(shared.results), skipped=skipped
    )
