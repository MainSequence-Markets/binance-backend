"""Size an account's target and allocate one holdings snapshot to its funds (ADR 0023).

ms-markets states the account target as exposure and reads no price (ms-markets ADR 0054). After
a holdings snapshot is published at time ``T``, the connector reads the account's target, sizes
every exposure into units with this sync's prices, and asks Markets to assign the snapshot to
the account's funds. Markets records each owner's target, what it was assigned and the delta.
The connector writes no target and stores no line.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Mapping, Sequence
from typing import Any

from ms_markets_connectors.services import allocation as _shared_allocation
from ms_markets_connectors.services.allocation import (
    MARKETS_REFUSALS,
    RETRYABLE_REFUSALS,
    UNREAD,
    FundAllocationResult,
    PriceReader,
    SizedAccountTarget,
    _number,
)

from binance_connectors.holdings.sizing import (
    AssetTerms,
    Exposure,
    FundAllocationError,
    PortfolioRebalancePending,
    size_targets,
)

logger = logging.getLogger(__name__)


# The Markets refusals of the target read, the plan and the allocation, in the connector's own
# words. Markets' detail can name stored rows, so it is kept only as the cause.


def markets_refusal(exc: Exception) -> Exception:
    return _shared_allocation.markets_refusal(exc, FundAllocationError=FundAllocationError)


def account_exposures(positions: Sequence[Any]) -> list[Exposure]:
    return _shared_allocation.account_exposures(
        positions, Exposure=Exposure, FundAllocationError=FundAllocationError
    )


def read_portfolio_weights(
    portfolio_identifiers: Sequence[str], *, at: dt.datetime
) -> dict[str, dict[str, float]]:
    from binance_connectors.markets_api import portfolio_weights_as_of

    return _shared_allocation.read_portfolio_weights(
        portfolio_identifiers, at=at, portfolio_weights_as_of=portfolio_weights_as_of
    )


def read_binance_details(asset_uids: Sequence[str]) -> dict[str, tuple[str, bool]]:
    from binance_connectors.assets.binance_asset_details import BinanceAssetDetailsTable
    from binance_connectors.runtime import start_markets_engine

    return _shared_allocation.read_details(
        asset_uids,
        AssetDetailsTable=BinanceAssetDetailsTable,
        start_markets_engine=start_markets_engine,
    )


def read_asset_terms(
    asset_identifiers: Sequence[str], *, price_reader: PriceReader
) -> dict[str, AssetTerms]:
    """Uid, latest trade and ``fractionable`` flag of each registered Binance asset.

    Two reads: this application's Binance details by canonical identifier (the identifier is
    ``BINANCE::<binance_asset_id>``, so no Markets read is needed), and one latest-trade request for
    their symbols. An asset the details table does not have is absent from the answer.
    """
    import json
    from decimal import Decimal

    from binance_connectors.assets.resolution import binance_details_by_identifier
    from binance_connectors.settings import FAMILY, QUOTE
    from binance_connectors.venue import quantity_step

    details = binance_details_by_identifier([i for i in asset_identifiers if i != QUOTE])

    def filters(row):
        payload = row.get("raw_payload")
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not payload and row.get("asset_class") not in {"crypto", "crypto_perp"}:
            return {}
        if (
            not payload
            or payload.get("symbol") != row["symbol"]
            or payload.get("quoteAsset") != QUOTE
            or (
                FAMILY == "usdm"
                and (
                    payload.get("contractType") != "PERPETUAL"
                    or payload.get("marginAsset") != QUOTE
                )
            )
        ):
            raise FundAllocationError(
                "invalid_asset_terms", "Missing or incompatible Binance instrument metadata."
            )
        multiplier = Decimal(str(payload.get("contractSize", 1)))
        if not multiplier.is_finite() or multiplier <= 0:
            raise FundAllocationError("invalid_asset_terms", "Invalid Binance contract multiplier.")
        return dict(quantity_step=quantity_step(payload), multiplier=multiplier)

    prices = price_reader(sorted({str(row["symbol"]) for row in details.values()}))
    return {
        identifier: AssetTerms(
            asset_uid=row["asset_uid"],
            price=_number(prices.get(str(row["symbol"]))),
            fractionable=bool(row["fractionable"]),
            **filters(row),
        )
        for identifier, row in details.items()
    }


"""``size_account_target``'s ``target`` when the caller has not read it."""


def size_account_target(
    account_uid: Any,
    *,
    valuation_time: dt.datetime,
    equity: float | None,
    price_reader: PriceReader,
    target: Any = UNREAD,
) -> SizedAccountTarget | None:
    from binance_connectors.markets_api import account_target_positions
    from binance_connectors.portfolios.rebalance_schedule import pending_first_rebalance
    from binance_connectors.settings import FAMILY

    from .perpetuals import portfolio_units_per_nav

    return _shared_allocation.size_account_target(
        account_uid,
        valuation_time=valuation_time,
        equity=equity,
        price_reader=price_reader,
        target=target,
        ports=_shared_allocation.SizeAccountTargetPorts(
            account_target_positions=account_target_positions,
            pending_first_rebalance=pending_first_rebalance,
            PortfolioRebalancePending=PortfolioRebalancePending,
            provider_read_asset_terms=read_asset_terms,
            size_targets=size_targets,
            provider_account_exposures=account_exposures,
            provider_markets_refusal=markets_refusal,
            provider_read_portfolio_weights=portfolio_units_per_nav
            if FAMILY == "usdm"
            else read_portfolio_weights,
            convert_units=_convert_units if FAMILY == "usdm" else None,
        ),
    )


def allocate_sized_target(account_uid: Any, sized: SizedAccountTarget) -> FundAllocationResult:
    from binance_connectors.markets_api import allocate_account_virtual_funds

    return _shared_allocation.allocate_sized_target(
        account_uid,
        sized,
        allocate_account_virtual_funds=allocate_account_virtual_funds,
        provider_markets_refusal=markets_refusal,
    )


def account_price_reader(credentials: Any) -> PriceReader:
    """Latest trades read with keys the caller already opened."""
    from binance_connectors.execution.services import binance_latest_trade_prices

    return binance_latest_trade_prices(credentials)


def registered_account_price_reader(account_uid: Any) -> PriceReader:
    """Latest trades read with the account's stored keys, resolved on the first read."""

    def read(symbols: Sequence[str]) -> Mapping[str, float]:
        from binance_connectors.account.credentials import resolve_registered_binance_credentials
        from binance_connectors.account.services import get_account_registration
        from binance_connectors.execution.services import binance_latest_trade_prices

        registration = get_account_registration(account_uid)
        if registration is None:
            raise LookupError("The Binance account registration does not exist.")
        credentials = resolve_registered_binance_credentials(registration)
        return binance_latest_trade_prices(credentials)(symbols)

    return read


def size_and_allocate(
    account_uid: Any,
    *,
    valuation_time: dt.datetime,
    equity: float | None,
    price_reader: PriceReader | None = None,
    target: Any = UNREAD,
) -> FundAllocationResult:
    return _shared_allocation.size_and_allocate(
        account_uid,
        valuation_time=valuation_time,
        equity=equity,
        price_reader=price_reader,
        target=target,
        provider_registered_account_price_reader=registered_account_price_reader,
        provider_allocate_sized_target=allocate_sized_target,
        provider_size_account_target=size_account_target,
    )


__all__ = [
    "MARKETS_REFUSALS",
    "UNREAD",
    "RETRYABLE_REFUSALS",
    "FundAllocationResult",
    "SizedAccountTarget",
    "account_exposures",
    "account_price_reader",
    "allocate_sized_target",
    "markets_refusal",
    "read_binance_details",
    "read_asset_terms",
    "read_portfolio_weights",
    "registered_account_price_reader",
    "size_account_target",
    "size_and_allocate",
]


def _convert_units(weights, assets):
    """Convert contract units per NAV to notional weights with the valuation terms."""
    from binance_connectors.settings import QUOTE

    from .sizing import _terms

    for legs in weights.values():
        for asset_id in legs:
            if asset_id != QUOTE:
                term = _terms(assets, asset_id)
                legs[asset_id] *= float(term.price) * float(term.multiplier)
