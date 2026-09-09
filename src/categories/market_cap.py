from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

USDM_FUTURE_ASSET_CLASS = "usdm-future"

EmitFn = Callable[[str], None]


@dataclass(frozen=True)
class TopMarketCapAssetCategoryRequest:
    asset_class: str = USDM_FUTURE_ASSET_CLASS
    top_n: int = 100
    quote_asset: str = "USDT"
    exclude_stablecoins: bool = True
    force_refresh_top_n_market_cap_state: bool = False


def _emit_json(emit: EmitFn, payload: dict[str, Any]) -> None:
    emit(json.dumps(payload, indent=2, sort_keys=True))


def _run_usdm_future_market_cap_category_creation(
    request: TopMarketCapAssetCategoryRequest,
    emit: EmitFn,
) -> None:
    from ..market_universe import (
        build_top_market_cap_asset_category_unique_identifier,
        resolve_top_market_cap_usdm_universe,
        sync_top_market_cap_futures_asset_category,
    )

    category_unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=request.top_n,
    )
    universe = resolve_top_market_cap_usdm_universe(
        top_n=request.top_n,
        quote_asset=request.quote_asset,
        exclude_stablecoins=request.exclude_stablecoins,
        force_refresh_market_cap_state=request.force_refresh_top_n_market_cap_state,
    )
    selection = universe.selection
    matched_spot_pairs = [symbol.display_symbol for symbol in selection.selected_spot_symbols]
    matched_future_pairs = [
        perpetual.display_symbol for perpetual in selection.selected_perpetual_symbols
    ]

    if not selection.selected_perpetual_symbols:
        from ..registration.top_market_cap import _resolve_registered_base_currency_asset_uids

        base_currency_asset_uids = _resolve_registered_base_currency_asset_uids(
            [symbol.base_asset for symbol in selection.selected_spot_symbols]
        )
        category = sync_top_market_cap_futures_asset_category(
            top_n=request.top_n,
            asset_uids=base_currency_asset_uids,
        )
        emit("Updated Binance market-cap asset category")
        _emit_json(
            emit,
            {
                "asset_class": USDM_FUTURE_ASSET_CLASS,
                "requested_top_n": request.top_n,
                "quote_asset": request.quote_asset.upper(),
                "exclude_stablecoins": request.exclude_stablecoins,
                "market_cap_source_refreshed": request.force_refresh_top_n_market_cap_state,
                "asset_category_unique_identifier": category.unique_identifier,
                "asset_category_uid": category.category_uid,
                "asset_category_asset_uids": category.asset_uids,
                "matched_top_market_cap_spot_pairs": matched_spot_pairs,
                "matched_trading_usdm_future_pairs": [],
                "missing_top_market_cap_symbols_without_spot_pair": (
                    selection.missing_market_cap_symbols
                ),
                "missing_top_spot_pairs_without_trading_usdm_future": (
                    selection.missing_top_spot_pairs_without_trading_future
                ),
                "market_cap_base_asset_uids": base_currency_asset_uids,
            },
        )
        emit(
            f"No trading {request.quote_asset.upper()} Binance USDM perpetuals matched "
            f"the selected top-{request.top_n} market-cap universe. "
            f"The category was refreshed with {len(base_currency_asset_uids)} "
            "matched base assets from the spot universe."
        )
        return

    from ..registration.top_market_cap import _resolve_registered_base_currency_asset_uids

    base_currency_asset_uids = _resolve_registered_base_currency_asset_uids(
        [perpetual.base_asset for perpetual in selection.selected_perpetual_symbols]
    )
    category = sync_top_market_cap_futures_asset_category(
        top_n=request.top_n,
        asset_uids=base_currency_asset_uids,
    )

    emit("Updated Binance market-cap asset category")
    _emit_json(
        emit,
        {
            "asset_class": USDM_FUTURE_ASSET_CLASS,
            "requested_top_n": request.top_n,
            "quote_asset": request.quote_asset.upper(),
            "exclude_stablecoins": request.exclude_stablecoins,
            "market_cap_source_refreshed": request.force_refresh_top_n_market_cap_state,
            "asset_category_unique_identifier": category.unique_identifier,
            "asset_category_uid": category.category_uid,
            "asset_category_asset_uids": category.asset_uids,
            "matched_top_market_cap_spot_pairs": matched_spot_pairs,
            "matched_trading_usdm_future_pairs": matched_future_pairs,
            "missing_top_market_cap_symbols_without_spot_pair": (
                selection.missing_market_cap_symbols
            ),
            "missing_top_spot_pairs_without_trading_usdm_future": (
                selection.missing_top_spot_pairs_without_trading_future
            ),
            "market_cap_base_asset_uids": base_currency_asset_uids,
        },
    )


def create_top_market_cap_asset_category(
    request: TopMarketCapAssetCategoryRequest,
    *,
    emit: EmitFn = print,
) -> None:
    if request.asset_class == USDM_FUTURE_ASSET_CLASS:
        _run_usdm_future_market_cap_category_creation(request, emit)
        return

    raise ValueError(f"Unsupported asset class for market-cap categories: {request.asset_class!r}")


__all__ = [
    "TopMarketCapAssetCategoryRequest",
    "USDM_FUTURE_ASSET_CLASS",
    "create_top_market_cap_asset_category",
]
