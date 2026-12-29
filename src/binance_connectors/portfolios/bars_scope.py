"""All historical constituents of active account portfolios on the requested bars profile."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from typing import Any

from ms_markets_connectors.services import portfolio_scope as _shared_portfolio_scope
from ms_markets_connectors.services.portfolio_scope import (
    AccountBarsScope,
)


def retired_portfolio_uids(portfolio_uids: Sequence[str], *, at: dt.datetime) -> set[str]:
    return _shared_portfolio_scope.retired_portfolio_uids(portfolio_uids, at=at)


def _normalized_profile(frequency_id: str, feed: str, adjustment: str) -> tuple[str, str, str]:
    from binance_connectors.market_data.binance_bars_support import (
        normalize_adjustment,
        normalize_feed,
        normalize_frequency_id,
    )

    return _shared_portfolio_scope._normalized_profile(
        frequency_id,
        feed,
        adjustment,
        normalize_adjustment=normalize_adjustment,
        normalize_feed=normalize_feed,
        normalize_frequency_id=normalize_frequency_id,
    )


def resolve_account_bars_scope(
    account_uid: Any,
    profile: tuple[str, str, str],
    *,
    at: dt.datetime | None = None,
) -> AccountBarsScope:
    from binance_connectors.market_data.configurations import (
        portfolio_bar_configurations,
    )
    from binance_connectors.portfolios.configurations import (
        portfolio_configurations_of_account,
    )
    from binance_connectors.portfolios.provided_weights import portfolio_signal_uid
    from binance_connectors.portfolios.signal_assets import assets_for_signals
    from binance_connectors.portfolios.signal_definitions import signal_definitions_by_uids

    return _shared_portfolio_scope.resolve_account_bars_scope(
        account_uid,
        profile,
        at=at,
        bar_configurations_for_account=None,
        portfolio_bar_configurations=portfolio_bar_configurations,
        portfolio_configurations_naming_any_bars=None,
        portfolio_configurations_of_account=portfolio_configurations_of_account,
        portfolio_signal_uid=portfolio_signal_uid,
        assets_for_signals=assets_for_signals,
        signal_definitions_by_uids=signal_definitions_by_uids,
        normalized_profile=_normalized_profile,
        provider_retired_portfolio_uids=retired_portfolio_uids,
    )


__all__ = ["AccountBarsScope", "resolve_account_bars_scope", "retired_portfolio_uids"]
