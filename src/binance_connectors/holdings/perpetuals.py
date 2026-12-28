"""Scale open contract quantities from the event ledger, including settled positions."""

from __future__ import annotations

import math

from binance_connectors.holdings.sizing import FundAllocationError
from binance_connectors.settings import QUOTE


def projected_units_per_nav(ledger, *, initial_nav):
    """Return signed open units per unit of NAV. A closed portfolio has only cash."""
    from msm_portfolios.accounting import project_portfolio_values, project_state

    if ledger is None or ledger.empty:
        return {}
    result = {}
    for identifier, events in ledger.sort_index().groupby("portfolio_identifier"):
        values = project_portfolio_values(events, initial_nav=initial_nav)
        if values.empty:
            continue
        nav = float(values["close"].iloc[-1]) * initial_nav
        if not math.isfinite(nav) or nav <= 0:
            raise FundAllocationError(
                "invalid_portfolio_nav", "Cannot scale a non-positive portfolio NAV."
            )
        state = project_state(events).reset_index().sort_values("time_index", kind="stable")
        positions = (
            state[state.state_kind == "position"].groupby("state_identifier", sort=False).tail(1)
        )
        units = {QUOTE: 0.0}
        for item in positions.itertuples():
            if item.is_closed:
                continue
            qty = float(item.quantity)
            if not math.isfinite(qty):
                raise FundAllocationError(
                    "invalid_portfolio_quantity", "Invalid open position in the ledger."
                )
            units[item.asset_identifier] = qty / nav
        result[str(identifier)] = units
    return result


def portfolio_units_per_nav(identifiers, *, at):
    from binance_connectors.instances import BinancePortfolioEventLedgerStorage
    from binance_connectors.portfolios.execution import LEDGER_INITIAL_NAV
    from metatables import TimeIndexTableRef

    if not identifiers:
        return {}
    table = BinancePortfolioEventLedgerStorage.get_time_index_meta_table()
    ledger = TimeIndexTableRef.from_uid(str(table.uid)).get_df_between_dates(
        dimension_filters={"portfolio_identifier": list(dict.fromkeys(identifiers))}, end_date=at
    )
    if ledger is not None and not ledger.empty:
        ledger = ledger[ledger.index.get_level_values("time_index") <= at]
    return projected_units_per_nav(ledger, initial_nav=LEDGER_INITIAL_NAV)
