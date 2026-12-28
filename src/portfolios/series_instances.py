"""This connector's private tables of Markets time-series contracts (ms-markets ADR 0047, 0060).

Each class is a contract-identical instance, declared with a class statement on its contract's
base and ``ProjectBase`` (ms-markets ADR 0066), in the ``binance-connectors`` namespace, and
migrated by ``src.migrations:migration``. Their tables are named
``binance_connectors__<contract>__<key>``: ``main`` for the signals, ``engine`` for the tables a
portfolio run writes, and the interpolated-price table is keyed by its configuration.

They are private: Markets never reads them. The computed signals, rebalance state, calendar
events, the event ledger and the interpolated prices are written by this connector's nodes and
read by them. What other applications read is published to Markets' own series: a signal's weights
by its own node, and a portfolio's weights and values by the portfolio run (docs/adr/0024).
"""

from __future__ import annotations

from typing import Any

from msm_portfolios.time_index.contract_instances import (
    PortfolioCalendarEventsInstance,
    PortfolioEventLedgerInstance,
    PortfolioRebalanceStateInstance,
)
from msm_portfolios.time_index.prices.storage import (
    InterpolatedPricesInstance,
    interpolated_prices_instance_key,
)
from msm_portfolios.time_index.signals.storage import SignalWeightsInstance

from src.base import ProjectBase
from src.data_nodes.binance_bars_storage import trade_time_bars_storage
from src.settings import PROJECT_NAMESPACE, PROJECT_TABLE_APP

SIGNALS_INSTANCE_KEY = "main"

# The tables ms-markets' portfolio engine writes. The engine before ms-markets 4 wrote tables of
# key ``main``, which revision 0023 dropped: their rows are not this engine's, and MetaTables
# keeps a table's progress when a migration deletes its rows, so a run would have skipped them.
ENGINE_INSTANCE_KEY = "engine"

# A portfolio configuration stores these two values and refuses any other.
INTERPOLATION_UPSAMPLE_FREQUENCY = "1d"
INTERPOLATION_RULE = "ffill"

_DAILY_BARS = trade_time_bars_storage("1d")


class BinanceSignalWeightsStorage(SignalWeightsInstance, ProjectBase):
    """The weights of every signal this connector computes."""

    __instance_key__ = SIGNALS_INSTANCE_KEY
    __metatable_namespace__ = PROJECT_NAMESPACE
    __markets_storage_app__ = PROJECT_TABLE_APP


class BinancePortfolioRebalanceStateStorage(PortfolioRebalanceStateInstance, ProjectBase):
    """Each portfolio's rebalance intents and fills."""

    __instance_key__ = ENGINE_INSTANCE_KEY
    __metatable_namespace__ = PROJECT_NAMESPACE
    __markets_storage_app__ = PROJECT_TABLE_APP


class BinancePortfolioCalendarEventsStorage(PortfolioCalendarEventsInstance, ProjectBase):
    """The session opens and closes the rebalance strategies follow."""

    __instance_key__ = ENGINE_INSTANCE_KEY
    __metatable_namespace__ = PROJECT_NAMESPACE
    __markets_storage_app__ = PROJECT_TABLE_APP


class BinancePortfolioEventLedgerStorage(PortfolioEventLedgerInstance, ProjectBase):
    """Each portfolio's ledger; its published weights and values are projections of it."""

    __instance_key__ = ENGINE_INSTANCE_KEY
    __metatable_namespace__ = PROJECT_NAMESPACE
    __markets_storage_app__ = PROJECT_TABLE_APP


class BinanceInterpolatedPrices1dStorage(InterpolatedPricesInstance, ProjectBase):
    """The interpolated prices of the 1d trade-time bars, keyed by Binance instrument.

    ms-markets keys the table by the bars table's physical name and cadence, the upsample
    frequency and the rule, none of which depends on the Environment, so one committed revision
    creates it everywhere.
    """

    __instance_key__ = interpolated_prices_instance_key(
        source_table_name=_DAILY_BARS.__table__.name,
        source_cadence=_DAILY_BARS.__cadence__,
        upsample_frequency_id=INTERPOLATION_UPSAMPLE_FREQUENCY,
        intraday_bar_interpolation_rule=INTERPOLATION_RULE,
    )
    __metatable_namespace__ = PROJECT_NAMESPACE
    __markets_storage_app__ = PROJECT_TABLE_APP
    __cadence__ = INTERPOLATION_UPSAMPLE_FREQUENCY


INTERPOLATED_PRICES_BY_BARS_TABLE: dict[str, type[Any]] = {
    _DAILY_BARS.__table__.name: BinanceInterpolatedPrices1dStorage,
}
"""The interpolated-price table of each bars table a portfolio can be valued from.

``InterpolatedPrices`` refuses any other class as its ``output_table``. Another bars table gets its
class here and its table in the revision that adds its bars."""


def interpolated_prices_storage(bars_table_name: str) -> type[Any]:
    """The interpolated-price table of one bars table, by the bars table's physical name."""

    try:
        return INTERPOLATED_PRICES_BY_BARS_TABLE[str(bars_table_name)]
    except KeyError:
        raise ValueError(
            f"Portfolios cannot be valued from {bars_table_name!s}: it has no interpolated-price "
            "table. Bars tables with one: " + ", ".join(sorted(INTERPOLATED_PRICES_BY_BARS_TABLE))
        ) from None


def provider_series_models() -> list[type[Any]]:
    """Every contract instance ``src.migrations:migration`` creates and registers."""

    return [
        BinanceSignalWeightsStorage,
        BinancePortfolioRebalanceStateStorage,
        BinancePortfolioCalendarEventsStorage,
        BinancePortfolioEventLedgerStorage,
        *INTERPOLATED_PRICES_BY_BARS_TABLE.values(),
    ]


__all__ = [
    "ENGINE_INSTANCE_KEY",
    "INTERPOLATED_PRICES_BY_BARS_TABLE",
    "INTERPOLATION_RULE",
    "INTERPOLATION_UPSAMPLE_FREQUENCY",
    "SIGNALS_INSTANCE_KEY",
    "BinanceInterpolatedPrices1dStorage",
    "BinancePortfolioCalendarEventsStorage",
    "BinancePortfolioEventLedgerStorage",
    "BinancePortfolioRebalanceStateStorage",
    "BinanceSignalWeightsStorage",
    "interpolated_prices_storage",
    "provider_series_models",
]
