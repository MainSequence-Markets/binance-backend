from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Callable

from ..assets import (
    build_usdm_perpetual_unique_identifier,
    resolve_registered_futures_assets_by_unique_identifier,
)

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


def _resolve_registered_usdm_perpetual_assets(
    *,
    selected_perpetual_symbols: list[Any],
) -> list[Any]:
    expected_unique_identifiers = [
        build_usdm_perpetual_unique_identifier(
            symbol.base_asset,
            symbol.quote_asset,
        )
        for symbol in selected_perpetual_symbols
    ]
    assets_by_unique_identifier = resolve_registered_futures_assets_by_unique_identifier(
        expected_unique_identifiers,
    )

    return [
        assets_by_unique_identifier[unique_identifier]
        for unique_identifier in expected_unique_identifiers
    ]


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
        asset_type=USDM_FUTURE_ASSET_CLASS,
        quote_asset=request.quote_asset,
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
        category = sync_top_market_cap_futures_asset_category(
            top_n=request.top_n,
            asset_type=USDM_FUTURE_ASSET_CLASS,
            quote_asset=request.quote_asset,
            asset_uids=[],
        )
        emit("Updated Binance market-cap futures asset category")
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
                "resolved_perpetual_assets": {},
            },
        )
        emit(
            f"No trading {request.quote_asset.upper()} Binance USDM perpetuals matched "
            f"the selected top-{request.top_n} market-cap universe. "
            "The category was refreshed to an empty asset set."
        )
        return

    resolved_assets = _resolve_registered_usdm_perpetual_assets(
        selected_perpetual_symbols=selection.selected_perpetual_symbols,
    )
    category = sync_top_market_cap_futures_asset_category(
        top_n=request.top_n,
        asset_type=USDM_FUTURE_ASSET_CLASS,
        quote_asset=request.quote_asset,
        asset_uids=[str(asset.uid) for asset in resolved_assets],
    )

    emit("Updated Binance market-cap futures asset category")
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
            "resolved_perpetual_assets": {
                asset.unique_identifier: str(asset.uid) for asset in resolved_assets
            },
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
