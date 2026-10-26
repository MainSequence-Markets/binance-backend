"""Execute one durable Universe-backed market-cap signal configuration."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import Any

from src.portfolios.configurations import (
    ensure_signal_metadata,
    get_signal_configuration,
)
from src.portfolios.universe_market_cap_signal import build_universe_market_cap_signal

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SignalExecutionResult:
    configuration_uid: str
    universe_uid: str
    derived_universe_uid: str | None
    asset_category_uid: str
    market_cap_dataset_identifier: str
    signal_uid: str
    observation_at: str
    market_cap_row_count: int
    signal_weight_row_count: int
    dataset_catalog: dict[str, Any] | None = None

    def summary(self) -> dict[str, Any]:
        return asdict(self)


def register_signal_series_catalog(configuration: Any, *, signal_uid: str) -> dict[str, Any] | None:
    """Bind a provider signal to this connector's signal instance in Markets after its run.

    ``PortfolioDatasets.register_signal`` (ms-markets ADR 0047) lets Markets read a signal no
    catalogued portfolio names, such as a signal with no portfolio or the source signal of a
    USD-M exposure signal. The rows are already written, so a refused binding (for example while
    the Markets workload has no ``data_viewer`` on the instance) does not fail the run: it is
    logged and reported as ``dataset_catalog.error``, and the next run binds again. ``None`` for a
    configuration on the core table.
    """

    from msm.api.remote import MarketsApiError

    from src.portfolios.series_storage import register_signal_series

    try:
        registration = register_signal_series(configuration, signal_uid=signal_uid)
    except (LookupError, PermissionError, ValueError, MarketsApiError) as exc:
        logger.warning(
            "Signal %s was not bound to its instance in Markets: %s", signal_uid, exc
        )
        return {"error": f"{type(exc).__name__}: {exc}"}
    if registration is None:
        return None
    dump = getattr(registration, "model_dump", None)
    return dump(mode="json") if callable(dump) else dict(registration)


def _run_rows(result: Any) -> int:
    if isinstance(result, tuple) and len(result) == 2:
        error, frame = result
        if error:
            raise RuntimeError("Signal DataNode update failed; inspect the JobRun logs.")
        return int(getattr(frame, "shape", (0,))[0])
    if hasattr(result, "shape"):
        return int(result.shape[0])
    return 0


def execute_signal_configuration(configuration_uid: Any) -> SignalExecutionResult:
    """Refresh the configured Universe boundary, then publish canonical weights."""
    from src.assets.msm_runtime import create_portfolio_markets_runtime
    from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage
    from src.universes.derived import (
        execute_derived_universe_plan,
        plan_derived_universe,
    )
    from src.universes.services import execute_asset_universe_plan, plan_asset_universe

    create_portfolio_markets_runtime()
    configuration = get_signal_configuration(configuration_uid)
    if configuration is None:
        raise LookupError(f"Signal configuration {configuration_uid!s} does not exist.")
    ensure_signal_metadata(configuration)
    if configuration.derived_universe_uid is not None:
        derived_plan = plan_derived_universe(configuration.derived_universe_uid)
        if derived_plan.blockers:
            raise ValueError(
                "Derived Universe plan is blocked: " + " ".join(derived_plan.blockers)
            )
        universe_result = execute_derived_universe_plan(derived_plan)
        plan = derived_plan.market_cap_plan
        asset_identifiers = list(derived_plan.target_asset_identifiers)
        asset_category_uid = derived_plan.asset_category_uid
    else:
        plan = plan_asset_universe(configuration.universe_uid)
        if plan.blockers:
            raise ValueError("Universe plan is blocked: " + " ".join(plan.blockers))
        universe_result = execute_asset_universe_plan(plan)
        asset_identifiers = [
            plan.asset_identifiers_by_symbol[record.symbol]
            for record in plan.selected_records
        ]
        asset_category_uid = str(plan.asset_category_uid)
    signal = build_universe_market_cap_signal(
        configuration,
        observed_at=plan.observed_at,
        asset_identifiers=asset_identifiers,
    )
    signal_result = signal.run(update_tree=False)
    catalog = register_signal_series_catalog(configuration, signal_uid=signal.signal_uid)
    return SignalExecutionResult(
        configuration_uid=str(configuration.uid),
        universe_uid=str(configuration.universe_uid),
        derived_universe_uid=(
            None
            if configuration.derived_universe_uid is None
            else str(configuration.derived_universe_uid)
        ),
        asset_category_uid=asset_category_uid,
        market_cap_dataset_identifier=str(BaseCurrencyMarketCapStorage.__metatable_identifier__),
        signal_uid=signal.signal_uid,
        observation_at=plan.observed_at.isoformat(),
        market_cap_row_count=int(universe_result["published_row_count"]),
        signal_weight_row_count=_run_rows(signal_result),
        dataset_catalog=catalog,
    )


__all__ = [
    "SignalExecutionResult",
    "execute_signal_configuration",
    "register_signal_series_catalog",
]
