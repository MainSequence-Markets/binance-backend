from __future__ import annotations

from dataclasses import dataclass

from .assets.binance_spot_source import (
    BinanceSpotSymbol,
    fetch_binance_spot_exchange_info,
    load_binance_spot_symbols,
)
from .assets.binance_usdm_futures_source import (
    BinanceUsdmPerpetualSymbol,
    fetch_binance_usdm_futures_exchange_info,
    load_binance_usdm_perpetual_symbols,
)
from .extractors import MarketCapEntry, get_market_cap_entries
from .stablecoins import STABLE_COINS_SYMBOLS, STABLECOIN_SYMBOLS, is_stablecoin_symbol

TOP_MARKET_CAP_ASSET_CATEGORY_PREFIX = "BINANCE__TOP"


@dataclass(frozen=True)
class TopMarketCapSpotSelection:
    selected_symbols: list[BinanceSpotSymbol]
    missing_market_cap_symbols: list[str]


@dataclass(frozen=True)
class TopMarketCapUsdmSelection:
    selected_spot_symbols: list[BinanceSpotSymbol]
    selected_perpetual_symbols: list[BinanceUsdmPerpetualSymbol]
    missing_market_cap_symbols: list[str]
    missing_top_spot_pairs_without_trading_future: list[str]


@dataclass(frozen=True)
class MarketsAssetCategorySyncResult:
    unique_identifier: str
    display_name: str
    asset_uids: list[str]
    category_uid: str


def _ordered_market_cap_asset_uids(asset_uids: list[str]) -> list[str]:
    ordered_asset_uids = list(dict.fromkeys(str(asset_uid) for asset_uid in asset_uids))
    if not ordered_asset_uids:
        raise ValueError(
            "Cannot sync the Binance top market-cap AssetCategory because no "
            "base asset UUIDs were provided."
        )
    return ordered_asset_uids


def _assert_category_memberships_replaced(
    *,
    unique_identifier: str,
    ordered_asset_uids: list[str],
    memberships: list,
) -> None:
    membership_asset_uids = [str(membership.asset_uid) for membership in memberships]
    if set(membership_asset_uids) == set(ordered_asset_uids) and len(
        membership_asset_uids
    ) == len(ordered_asset_uids):
        return

    missing_asset_uids = sorted(set(ordered_asset_uids) - set(membership_asset_uids))
    unexpected_asset_uids = sorted(set(membership_asset_uids) - set(ordered_asset_uids))
    raise RuntimeError(
        f"AssetCategory {unique_identifier!r} membership replacement did not persist "
        "the requested base assets. "
        f"requested={len(ordered_asset_uids)} persisted={len(membership_asset_uids)} "
        f"missing={missing_asset_uids!r} unexpected={unexpected_asset_uids!r}"
    )


@dataclass(frozen=True)
class ResolvedTopMarketCapSpotUniverse:
    market_cap_entries: list[MarketCapEntry]
    spot_exchange_info: dict
    selection: TopMarketCapSpotSelection


@dataclass(frozen=True)
class ResolvedTopMarketCapUsdmUniverse:
    market_cap_entries: list[MarketCapEntry]
    spot_exchange_info: dict
    futures_exchange_info: dict
    selection: TopMarketCapUsdmSelection


def build_top_market_cap_asset_category_unique_identifier(
    *,
    top_n: int,
) -> str:
    if top_n <= 0:
        raise ValueError("top_n must be greater than 0")
    return f"{TOP_MARKET_CAP_ASSET_CATEGORY_PREFIX}_{top_n}_MCAP"


def sync_top_market_cap_spot_asset_category(
    *,
    top_n: int,
    asset_uids: list[str],
) -> MarketsAssetCategorySyncResult:
    from msm.api.assets import AssetCategory

    from .assets import create_spot_markets_runtime

    unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=top_n,
    )
    description = (
        f"Current Binance top-{top_n} market-cap universe backed by ms-markets base assets."
    )

    create_spot_markets_runtime(include_categories=True)
    ordered_asset_uids = _ordered_market_cap_asset_uids(asset_uids)
    category = AssetCategory.upsert(
        unique_identifier=unique_identifier,
        display_name=unique_identifier,
        description=description,
    )
    memberships = AssetCategory.replace_memberships(
        category_uid=category.uid,
        asset_uids=ordered_asset_uids,
    )
    _assert_category_memberships_replaced(
        unique_identifier=unique_identifier,
        ordered_asset_uids=ordered_asset_uids,
        memberships=memberships,
    )

    return MarketsAssetCategorySyncResult(
        unique_identifier=category.unique_identifier,
        display_name=category.display_name,
        asset_uids=ordered_asset_uids,
        category_uid=str(category.uid),
    )


def sync_top_market_cap_futures_asset_category(
    *,
    top_n: int,
    asset_uids: list[str],
) -> MarketsAssetCategorySyncResult:
    from msm.api.assets import AssetCategory

    from .assets import create_futures_markets_runtime

    unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=top_n,
    )
    description = (
        f"Current Binance top-{top_n} market-cap universe backed by ms-markets base assets."
    )

    create_futures_markets_runtime(include_categories=True)
    ordered_asset_uids = _ordered_market_cap_asset_uids(asset_uids)
    category = AssetCategory.upsert(
        unique_identifier=unique_identifier,
        display_name=unique_identifier,
        description=description,
    )
    memberships = AssetCategory.replace_memberships(
        category_uid=category.uid,
        asset_uids=ordered_asset_uids,
    )
    _assert_category_memberships_replaced(
        unique_identifier=unique_identifier,
        ordered_asset_uids=ordered_asset_uids,
        memberships=memberships,
    )

    return MarketsAssetCategorySyncResult(
        unique_identifier=category.unique_identifier,
        display_name=category.display_name,
        asset_uids=ordered_asset_uids,
        category_uid=str(category.uid),
    )


def market_cap_rank_by_symbol(market_cap_entries: list[MarketCapEntry]) -> dict[str, int]:
    return {entry.symbol.upper(): entry.rank for entry in market_cap_entries}


def _market_cap_source_limit(top_n: int, *, exclude_stablecoins: bool) -> int:
    if top_n <= 0:
        raise ValueError("top_n must be greater than 0")
    if not exclude_stablecoins:
        return top_n
    return top_n + len(STABLE_COINS_SYMBOLS)


def _eligible_market_cap_entries(
    *,
    market_cap_entries: list[MarketCapEntry],
    quote_asset: str,
    top_n: int | None,
    exclude_stablecoins: bool,
) -> list[MarketCapEntry]:
    target_quote_asset = quote_asset.upper()
    eligible: list[MarketCapEntry] = []
    for entry in sorted(market_cap_entries, key=lambda item: item.rank):
        symbol = entry.symbol.upper()
        if symbol == target_quote_asset:
            continue
        if exclude_stablecoins and is_stablecoin_symbol(symbol):
            continue
        eligible.append(entry)
        if top_n is not None and len(eligible) >= top_n:
            break
    return eligible


def select_top_market_cap_spot_symbols(
    *,
    market_cap_entries: list[MarketCapEntry],
    quote_asset: str,
    spot_exchange_info: dict,
    top_n: int | None = None,
    exclude_stablecoins: bool = True,
) -> TopMarketCapSpotSelection:
    target_quote_asset = quote_asset.upper()
    eligible_market_cap_entries = _eligible_market_cap_entries(
        market_cap_entries=market_cap_entries,
        quote_asset=quote_asset,
        top_n=top_n,
        exclude_stablecoins=exclude_stablecoins,
    )
    market_cap_rank = market_cap_rank_by_symbol(eligible_market_cap_entries)
    spot_symbols = load_binance_spot_symbols(spot_exchange_info)
    selected_symbols = [
        symbol
        for symbol in spot_symbols
        if symbol.quote_asset.upper() == target_quote_asset
        and symbol.base_asset.upper() != target_quote_asset
        and symbol.base_asset.upper() in market_cap_rank
    ]
    selected_symbols.sort(key=lambda symbol: market_cap_rank[symbol.base_asset.upper()])

    matched_base_assets = {symbol.base_asset.upper() for symbol in selected_symbols}
    missing_market_cap_symbols = [
        entry.symbol
        for entry in eligible_market_cap_entries
        if entry.symbol.upper() not in matched_base_assets
    ]
    return TopMarketCapSpotSelection(
        selected_symbols=selected_symbols,
        missing_market_cap_symbols=missing_market_cap_symbols,
    )


def select_top_market_cap_usdm_perpetual_symbols(
    *,
    market_cap_entries: list[MarketCapEntry],
    quote_asset: str,
    spot_exchange_info: dict,
    futures_exchange_info: dict,
    top_n: int | None = None,
    exclude_stablecoins: bool = True,
) -> TopMarketCapUsdmSelection:
    spot_selection = select_top_market_cap_spot_symbols(
        market_cap_entries=market_cap_entries,
        quote_asset=quote_asset,
        spot_exchange_info=spot_exchange_info,
        top_n=top_n,
        exclude_stablecoins=exclude_stablecoins,
    )
    market_cap_rank = market_cap_rank_by_symbol(
        _eligible_market_cap_entries(
            market_cap_entries=market_cap_entries,
            quote_asset=quote_asset,
            top_n=top_n,
            exclude_stablecoins=exclude_stablecoins,
        )
    )
    target_quote_asset = quote_asset.upper()

    top_spot_pair_keys = {
        (symbol.base_asset.upper(), symbol.quote_asset.upper())
        for symbol in spot_selection.selected_symbols
    }
    perpetual_symbols = load_binance_usdm_perpetual_symbols(futures_exchange_info)
    selected_perpetual_symbols = [
        symbol
        for symbol in perpetual_symbols
        if symbol.quote_asset.upper() == target_quote_asset
        and symbol.status == "TRADING"
        and (symbol.base_asset.upper(), symbol.quote_asset.upper()) in top_spot_pair_keys
    ]
    selected_perpetual_symbols.sort(key=lambda symbol: market_cap_rank[symbol.base_asset.upper()])

    selected_future_pair_keys = {
        (symbol.base_asset.upper(), symbol.quote_asset.upper())
        for symbol in selected_perpetual_symbols
    }
    missing_top_spot_pairs_without_trading_future = [
        symbol.display_symbol
        for symbol in spot_selection.selected_symbols
        if (symbol.base_asset.upper(), symbol.quote_asset.upper()) not in selected_future_pair_keys
    ]
    return TopMarketCapUsdmSelection(
        selected_spot_symbols=spot_selection.selected_symbols,
        selected_perpetual_symbols=selected_perpetual_symbols,
        missing_market_cap_symbols=spot_selection.missing_market_cap_symbols,
        missing_top_spot_pairs_without_trading_future=missing_top_spot_pairs_without_trading_future,
    )


def resolve_top_market_cap_spot_universe(
    *,
    top_n: int,
    quote_asset: str,
    force_refresh_market_cap_state: bool = False,
    exclude_stablecoins: bool = True,
) -> ResolvedTopMarketCapSpotUniverse:
    market_cap_entries = get_market_cap_entries(
        top_n=_market_cap_source_limit(
            top_n,
            exclude_stablecoins=exclude_stablecoins,
        ),
        force_refresh=force_refresh_market_cap_state,
    )
    spot_exchange_info = fetch_binance_spot_exchange_info()
    selection = select_top_market_cap_spot_symbols(
        market_cap_entries=market_cap_entries,
        quote_asset=quote_asset,
        spot_exchange_info=spot_exchange_info,
        top_n=top_n,
        exclude_stablecoins=exclude_stablecoins,
    )
    return ResolvedTopMarketCapSpotUniverse(
        market_cap_entries=market_cap_entries,
        spot_exchange_info=spot_exchange_info,
        selection=selection,
    )


def resolve_top_market_cap_usdm_universe(
    *,
    top_n: int,
    quote_asset: str,
    force_refresh_market_cap_state: bool = False,
    exclude_stablecoins: bool = True,
) -> ResolvedTopMarketCapUsdmUniverse:
    market_cap_entries = get_market_cap_entries(
        top_n=_market_cap_source_limit(
            top_n,
            exclude_stablecoins=exclude_stablecoins,
        ),
        force_refresh=force_refresh_market_cap_state,
    )
    spot_exchange_info = fetch_binance_spot_exchange_info()
    futures_exchange_info = fetch_binance_usdm_futures_exchange_info()
    selection = select_top_market_cap_usdm_perpetual_symbols(
        market_cap_entries=market_cap_entries,
        quote_asset=quote_asset,
        spot_exchange_info=spot_exchange_info,
        futures_exchange_info=futures_exchange_info,
        top_n=top_n,
        exclude_stablecoins=exclude_stablecoins,
    )
    return ResolvedTopMarketCapUsdmUniverse(
        market_cap_entries=market_cap_entries,
        spot_exchange_info=spot_exchange_info,
        futures_exchange_info=futures_exchange_info,
        selection=selection,
    )


__all__ = [
    "MarketsAssetCategorySyncResult",
    "ResolvedTopMarketCapSpotUniverse",
    "ResolvedTopMarketCapUsdmUniverse",
    "STABLE_COINS_SYMBOLS",
    "STABLECOIN_SYMBOLS",
    "TopMarketCapSpotSelection",
    "TopMarketCapUsdmSelection",
    "TOP_MARKET_CAP_ASSET_CATEGORY_PREFIX",
    "build_top_market_cap_asset_category_unique_identifier",
    "is_stablecoin_symbol",
    "market_cap_rank_by_symbol",
    "resolve_top_market_cap_spot_universe",
    "resolve_top_market_cap_usdm_universe",
    "select_top_market_cap_spot_symbols",
    "select_top_market_cap_usdm_perpetual_symbols",
    "sync_top_market_cap_futures_asset_category",
    "sync_top_market_cap_spot_asset_category",
]
