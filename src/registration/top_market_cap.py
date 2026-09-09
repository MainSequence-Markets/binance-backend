from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

SPOT_ASSET_CLASS = "spot"
USDM_FUTURE_ASSET_CLASS = "usdm-future"

EmitFn = Callable[[str], None]


@dataclass(frozen=True)
class TopMarketCapRegistrationRequest:
    asset_class: str = SPOT_ASSET_CLASS
    top_n: int = 100
    quote_asset: str = "USDT"
    exclude_stablecoins: bool = True
    attach_pricing_details: bool = False
    force_refresh_top_n_market_cap_state: bool = False


def _emit_json(emit: EmitFn, payload: dict) -> None:
    emit(json.dumps(payload, indent=2, sort_keys=True))


def _base_currency_asset_uids_from_spot_results(plan, results: dict) -> list[str]:
    """Return ordered base-currency UIDs for the selected market-cap spot pairs."""

    return list(
        dict.fromkeys(
            str(results["currencies"][spot_pair.base_asset_unique_identifier].uid)
            for spot_pair in plan.spot_pairs
        )
    )


def _resolve_registered_base_currency_asset_uids(base_symbols: list[str]) -> list[str]:
    from msm.api.assets import Asset
    from msm.api.base import operation_result_rows
    from msm.repositories.crud import search_model

    from ..assets.binance_spot import build_currency_unique_identifier
    from ..assets.msm_runtime import create_spot_markets_runtime

    unique_identifiers = list(
        dict.fromkeys(build_currency_unique_identifier(symbol) for symbol in base_symbols)
    )
    if not unique_identifiers:
        return []

    create_spot_markets_runtime(include_categories=True)
    result = search_model(
        Asset._active_context(),
        model=Asset.__table__,
        in_filters={"unique_identifier": unique_identifiers},
        limit=max(500, len(unique_identifiers)),
    )
    assets = [Asset.model_validate(row) for row in operation_result_rows(result)]
    assets_by_unique_identifier = {
        asset.unique_identifier: asset
        for asset in assets
    }
    missing = [
        unique_identifier
        for unique_identifier in unique_identifiers
        if unique_identifier not in assets_by_unique_identifier
    ]
    if missing:
        raise RuntimeError(
            "Cannot sync the market-cap AssetCategory because these base currency "
            f"assets are not registered: {missing!r}. Run the spot top-market-cap "
            "registration path first so the category can be keyed by base assets."
        )
    return [
        str(assets_by_unique_identifier[unique_identifier].uid)
        for unique_identifier in unique_identifiers
    ]


def _run_spot_registration(request: TopMarketCapRegistrationRequest, emit: EmitFn) -> None:
    from ..assets import (
        build_spot_registration_plan_for_symbols,
        register_binance_spot_assets,
        resolve_binance_spot_registration_plan,
    )
    from ..market_universe import (
        build_top_market_cap_asset_category_unique_identifier,
        resolve_top_market_cap_spot_universe,
        sync_top_market_cap_spot_asset_category,
    )

    category_unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=request.top_n,
    )
    selection = resolve_top_market_cap_spot_universe(
        top_n=request.top_n,
        quote_asset=request.quote_asset,
        exclude_stablecoins=request.exclude_stablecoins,
        force_refresh_market_cap_state=request.force_refresh_top_n_market_cap_state,
    )
    selection = selection.selection
    selected_symbols = selection.selected_symbols
    missing_market_cap_symbols = selection.missing_market_cap_symbols
    if not selected_symbols:
        emit("Planned Binance SPOT registration")
        _emit_json(
            emit,
            {
                "asset_class": SPOT_ASSET_CLASS,
                "requested_top_n": request.top_n,
                "exclude_stablecoins": request.exclude_stablecoins,
                "market_cap_source_refreshed": request.force_refresh_top_n_market_cap_state,
                "asset_category_unique_identifier": category_unique_identifier,
                "asset_category_uid": None,
                "asset_category_asset_uids": [],
                "matched_base_assets": [],
                "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
                "existing_currencies": {},
                "currencies_to_create": [],
                "existing_spot_pairs": {},
                "spot_pairs_to_create": [],
            },
        )
        emit(
            f"No {request.quote_asset.upper()} Binance SPOT pairs matched the selected "
            f"top-{request.top_n} market-cap universe."
        )
        raise RuntimeError(
            f"Cannot sync {category_unique_identifier} because no "
            f"{request.quote_asset.upper()} Binance SPOT pairs matched the selected "
            f"top-{request.top_n} market-cap universe."
        )

    plan = build_spot_registration_plan_for_symbols(selected_symbols)
    registration_resolution = resolve_binance_spot_registration_plan(plan)
    if registration_resolution.has_conflicts:
        raise RuntimeError(
            "Conflicting existing ms-markets spot assets were found for the planned top-N registration:\n"
            + json.dumps(
                registration_resolution.conflicting_assets_by_unique_identifier,
                indent=2,
                sort_keys=True,
            )
        )

    matched_base_assets = [spot_pair.base_asset_symbol for spot_pair in plan.spot_pairs]
    currencies_to_create = [
        {
            "unique_identifier": asset.unique_identifier,
            "asset_type": "currency",
        }
        for asset in registration_resolution.missing_currencies
    ]

    emit("Planned Binance SPOT registration")
    _emit_json(
        emit,
        {**plan.summary(), **registration_resolution.summary()},
    )
    emit(f"Requested top-N market-cap assets: {request.top_n}")
    emit(
        "Market-cap source refreshed: "
        f"{request.force_refresh_top_n_market_cap_state}"
    )
    emit(f"Stablecoin base assets excluded: {request.exclude_stablecoins}")
    emit(f"Target asset category: {category_unique_identifier}")
    emit(
        f"Matched {request.quote_asset.upper()} spot pairs: "
        f"{len(plan.spot_pairs)}"
    )
    emit("Existing currencies:")
    for unique_identifier, asset_id in (
        registration_resolution.existing_currency_uids_by_unique_identifier.items()
    ):
        emit(f"  - {unique_identifier} (uid={asset_id})")
    emit("Currencies to create:")
    for asset in registration_resolution.missing_currencies:
        emit(f"  - {asset.unique_identifier}")
    emit("Existing spot pairs:")
    for unique_identifier, asset_id in (
        registration_resolution.existing_spot_pair_uids_by_unique_identifier.items()
    ):
        emit(f"  - {unique_identifier} (uid={asset_id})")
    emit("Spot pairs to create:")
    for asset in registration_resolution.missing_spot_pairs:
        emit(f"  - {asset.unique_identifier}")
    _emit_json(
        emit,
        {
            "asset_class": SPOT_ASSET_CLASS,
            "requested_top_n": request.top_n,
            "exclude_stablecoins": request.exclude_stablecoins,
            "market_cap_source_refreshed": request.force_refresh_top_n_market_cap_state,
            "asset_category_unique_identifier": category_unique_identifier,
            "matched_base_assets": matched_base_assets,
            "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
            "existing_currencies": {
                unique_identifier: str(asset_uid)
                for unique_identifier, asset_uid in (
                    registration_resolution.existing_currency_uids_by_unique_identifier.items()
                )
            },
            "currencies_to_create": currencies_to_create,
            "existing_spot_pairs": {
                unique_identifier: str(asset_uid)
                for unique_identifier, asset_uid in (
                    registration_resolution.existing_spot_pair_uids_by_unique_identifier.items()
                )
            },
            "spot_pairs_to_create": [
                {
                    "unique_identifier": spot_pair.unique_identifier,
                    "base_asset_unique_identifier": spot_pair.base_asset_unique_identifier,
                    "quote_asset_unique_identifier": spot_pair.quote_asset_unique_identifier,
                    "pricing_configuration": spot_pair.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                }
                for spot_pair in registration_resolution.missing_spot_pairs
            ],
        },
    )
    emit(
        "MainSequence SPOT sync to execute: "
        f"create {len(registration_resolution.missing_currencies)} currencies, "
        f"create {len(registration_resolution.missing_spot_pairs)} spot pairs, "
        "refresh Binance asset characteristics, and replace "
        f"{category_unique_identifier} memberships for {len(plan.spot_pairs)} "
        "resolved base currencies."
    )
    if (
        not registration_resolution.missing_currencies
        and not registration_resolution.missing_spot_pairs
    ):
        emit(
            "No new SPOT assets are planned; continuing because Binance "
            "sidecar metadata and AssetCategory membership are still synchronized."
        )
    emit(
        "Syncing Binance SPOT assets, sidecar metadata, and AssetCategory "
        "membership in MainSequence..."
    )
    results = register_binance_spot_assets(
        plan=plan,
        attach_pricing_details=request.attach_pricing_details,
        registration_resolution=registration_resolution,
    )
    category = sync_top_market_cap_spot_asset_category(
        top_n=request.top_n,
        asset_uids=_base_currency_asset_uids_from_spot_results(plan, results),
    )
    _emit_json(
        emit,
        {
            "asset_class": SPOT_ASSET_CLASS,
            "requested_top_n": request.top_n,
            "exclude_stablecoins": request.exclude_stablecoins,
            "market_cap_source_refreshed": request.force_refresh_top_n_market_cap_state,
            "asset_category_unique_identifier": category.unique_identifier,
            "asset_category_uid": category.category_uid,
            "asset_category_asset_uids": category.asset_uids,
            "matched_base_assets": matched_base_assets,
            "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
            "resolved_currencies": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["currencies"].items()
            },
            "resolved_spot_pairs": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["spot_pairs"].items()
            },
            "existing_currencies": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["existing_currencies"].items()
            },
            "existing_spot_pairs": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["existing_spot_pairs"].items()
            },
            "created_currencies": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["created_currencies"].items()
            },
            "created_spot_pairs": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["created_spot_pairs"].items()
            },
        },
    )


def _run_usdm_future_registration(
    request: TopMarketCapRegistrationRequest,
    emit: EmitFn,
) -> None:
    from ..assets import (
        build_usdm_futures_registration_plan_for_symbols,
        register_binance_futures_assets,
        resolve_binance_futures_registration_plan,
    )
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
    spot_exchange_info = universe.spot_exchange_info
    futures_exchange_info = universe.futures_exchange_info
    selected_spot_symbols = selection.selected_spot_symbols
    selected_perpetual_symbols = selection.selected_perpetual_symbols
    missing_market_cap_symbols = selection.missing_market_cap_symbols
    missing_top_spot_pairs_without_trading_future = (
        selection.missing_top_spot_pairs_without_trading_future
    )
    if not selected_perpetual_symbols:
        matched_spot_pairs = [symbol.display_symbol for symbol in selected_spot_symbols]
        category = sync_top_market_cap_futures_asset_category(
            top_n=request.top_n,
            asset_uids=_resolve_registered_base_currency_asset_uids(
                [symbol.base_asset for symbol in selected_spot_symbols]
            ),
        )
        emit("Planned Binance USDM futures registration")
        _emit_json(
            emit,
            {
                "asset_class": USDM_FUTURE_ASSET_CLASS,
                "requested_top_n": request.top_n,
                "exclude_stablecoins": request.exclude_stablecoins,
                "market_cap_source_refreshed": request.force_refresh_top_n_market_cap_state,
                "asset_category_unique_identifier": category.unique_identifier,
                "asset_category_uid": category.category_uid,
                "asset_category_asset_uids": category.asset_uids,
                "matched_top_market_cap_spot_pairs": matched_spot_pairs,
                "matched_trading_usdm_future_pairs": [],
                "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
                "missing_top_spot_pairs_without_trading_usdm_future": (
                    missing_top_spot_pairs_without_trading_future
                ),
                "existing_currency_references": {},
                "currency_references_to_create": [],
                "existing_underlying_indexes": {},
                "underlying_indexes_to_create": [],
                "existing_perpetuals": {},
                "perpetuals_to_create": [],
            },
        )
        emit(
            f"No trading {request.quote_asset.upper()} Binance USDM perpetuals matched "
            f"the selected top-{request.top_n} spot universe."
        )
        return

    plan = build_usdm_futures_registration_plan_for_symbols(
        selected_perpetual_symbols,
        futures_exchange_info=futures_exchange_info,
        spot_exchange_info=spot_exchange_info,
    )
    registration_resolution = resolve_binance_futures_registration_plan(plan)
    if registration_resolution.has_conflicts:
        raise RuntimeError(
            "Conflicting existing ms-markets futures assets were found for the planned top-N registration:\n"
            + json.dumps(
                registration_resolution.conflicting_assets_by_unique_identifier,
                indent=2,
                sort_keys=True,
            )
        )

    matched_spot_pairs = [symbol.display_symbol for symbol in selected_spot_symbols]
    matched_future_pairs = [
        perpetual.display_symbol for perpetual in selected_perpetual_symbols
    ]
    currency_references_to_create = [
        {
            "unique_identifier": unique_identifier,
            "asset_type": "currency",
        }
        for unique_identifier in registration_resolution.missing_currency_unique_identifiers
    ]
    underlying_indexes_to_create = [
        index.model_dump(mode="json")
        for index in registration_resolution.missing_indexes
    ]

    emit("Planned Binance USDM futures registration")
    _emit_json(
        emit,
        {**plan.summary(), **registration_resolution.summary()},
    )
    emit(f"Requested top-N market-cap assets: {request.top_n}")
    emit(
        "Market-cap source refreshed: "
        f"{request.force_refresh_top_n_market_cap_state}"
    )
    emit(f"Stablecoin base assets excluded: {request.exclude_stablecoins}")
    emit(f"Target asset category: {category_unique_identifier}")
    emit(
        f"Matched {request.quote_asset.upper()} top-market-cap spot pairs: "
        f"{len(selected_spot_symbols)}"
    )
    emit(f"Matched trading USDM futures pairs: {len(selected_perpetual_symbols)}")
    emit("Existing futures currency references:")
    for unique_identifier, asset_uid in (
        registration_resolution.existing_currency_uids_by_unique_identifier.items()
    ):
        emit(f"  - {unique_identifier} (uid={asset_uid})")
    emit("Futures currency references to create:")
    for unique_identifier in registration_resolution.missing_currency_unique_identifiers:
        emit(f"  - {unique_identifier}")
    emit("Existing underlying indexes:")
    for unique_identifier, index_uid in (
        registration_resolution.existing_index_uids_by_unique_identifier.items()
    ):
        emit(f"  - {unique_identifier} (uid={index_uid})")
    emit("Underlying indexes to create:")
    for index in registration_resolution.missing_indexes:
        emit(f"  - {index.unique_identifier}")
    emit("Existing USDM perpetuals:")
    for unique_identifier, asset_uid in (
        registration_resolution.existing_future_uids_by_unique_identifier.items()
    ):
        emit(f"  - {unique_identifier} (uid={asset_uid})")
    emit("USDM perpetuals to create:")
    for asset in registration_resolution.missing_futures:
        emit(f"  - {asset.unique_identifier}")
    _emit_json(
        emit,
        {
            "asset_class": USDM_FUTURE_ASSET_CLASS,
            "requested_top_n": request.top_n,
            "exclude_stablecoins": request.exclude_stablecoins,
            "market_cap_source_refreshed": request.force_refresh_top_n_market_cap_state,
            "asset_category_unique_identifier": category_unique_identifier,
            "matched_top_market_cap_spot_pairs": matched_spot_pairs,
            "matched_trading_usdm_future_pairs": matched_future_pairs,
            "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
            "missing_top_spot_pairs_without_trading_usdm_future": (
                missing_top_spot_pairs_without_trading_future
            ),
            "existing_currency_references": {
                unique_identifier: str(asset_uid)
                for unique_identifier, asset_uid in (
                    registration_resolution.existing_currency_uids_by_unique_identifier.items()
                )
            },
            "currency_references_to_create": currency_references_to_create,
            "existing_underlying_indexes": {
                unique_identifier: str(index_uid)
                for unique_identifier, index_uid in (
                    registration_resolution.existing_index_uids_by_unique_identifier.items()
                )
            },
            "underlying_indexes_to_create": underlying_indexes_to_create,
            "existing_perpetuals": (
                {
                    unique_identifier: str(asset_uid)
                    for unique_identifier, asset_uid in (
                        registration_resolution.existing_future_uids_by_unique_identifier.items()
                    )
                }
            ),
            "perpetuals_to_create": [
                {
                    "unique_identifier": perpetual.unique_identifier,
                    "base_asset_unique_identifier": perpetual.base_asset_unique_identifier,
                    "quote_asset_unique_identifier": perpetual.quote_asset_unique_identifier,
                    "margin_asset_unique_identifier": perpetual.margin_asset_unique_identifier,
                    "spot_reference_unique_identifier": (
                        perpetual.spot_reference_unique_identifier
                    ),
                    "pricing_configuration": perpetual.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                }
                for perpetual in registration_resolution.missing_futures
            ],
        },
    )
    emit(
        "MainSequence USDM futures sync to execute: "
        "create "
        f"{len(registration_resolution.missing_currency_unique_identifiers)} "
        "currency references, "
        f"create {len(registration_resolution.missing_indexes)} underlying indexes, "
        f"create {len(registration_resolution.missing_futures)} perpetuals, "
        "and replace "
        f"{category_unique_identifier} memberships for {len(plan.perpetuals)} "
        "resolved base currencies."
    )
    if (
        not registration_resolution.missing_currency_unique_identifiers
        and not registration_resolution.missing_indexes
        and not registration_resolution.missing_futures
    ):
        emit(
            "No new USDM futures assets are planned; continuing because "
            "AssetCategory membership is still synchronized."
        )
    emit(
        "Syncing Binance USDM futures assets, indexes, and AssetCategory "
        "membership in MainSequence..."
    )
    results = register_binance_futures_assets(
        plan,
        attach_pricing_details=request.attach_pricing_details,
        registration_resolution=registration_resolution,
    )
    category = sync_top_market_cap_futures_asset_category(
        top_n=request.top_n,
        asset_uids=_resolve_registered_base_currency_asset_uids(
            [perpetual.base_asset_symbol for perpetual in plan.perpetuals]
        ),
    )
    _emit_json(
        emit,
        {
            "asset_class": USDM_FUTURE_ASSET_CLASS,
            "requested_top_n": request.top_n,
            "exclude_stablecoins": request.exclude_stablecoins,
            "market_cap_source_refreshed": request.force_refresh_top_n_market_cap_state,
            "asset_category_unique_identifier": category.unique_identifier,
            "asset_category_uid": category.category_uid,
            "asset_category_asset_uids": category.asset_uids,
            "matched_top_market_cap_spot_pairs": matched_spot_pairs,
            "matched_trading_usdm_future_pairs": matched_future_pairs,
            "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
            "missing_top_spot_pairs_without_trading_usdm_future": (
                missing_top_spot_pairs_without_trading_future
            ),
            "resolved_currency_references": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["currency_references"].items()
            },
            "resolved_underlying_indexes": {
                unique_identifier: str(index.uid)
                for unique_identifier, index in results["underlying_indexes"].items()
            },
            "resolved_perpetuals": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["futures"].items()
            },
            "existing_currency_references": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["existing_currency_references"].items()
            },
            "existing_underlying_indexes": {
                unique_identifier: str(index.uid)
                for unique_identifier, index in results["existing_underlying_indexes"].items()
            },
            "existing_perpetuals": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["existing_futures"].items()
            },
            "created_currency_references": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["created_currency_references"].items()
            },
            "created_underlying_indexes": {
                unique_identifier: str(index.uid)
                for unique_identifier, index in results["created_underlying_indexes"].items()
            },
            "created_perpetuals": {
                unique_identifier: str(asset.uid)
                for unique_identifier, asset in results["created_futures"].items()
            },
        },
    )


def run_top_market_cap_registration(
    request: TopMarketCapRegistrationRequest,
    *,
    emit: EmitFn = print,
) -> None:
    if request.asset_class == SPOT_ASSET_CLASS:
        _run_spot_registration(request, emit)
        return

    if request.asset_class == USDM_FUTURE_ASSET_CLASS:
        _run_usdm_future_registration(request, emit)
        return

    raise ValueError(f"Unsupported asset class: {request.asset_class!r}")


__all__ = [
    "SPOT_ASSET_CLASS",
    "USDM_FUTURE_ASSET_CLASS",
    "TopMarketCapRegistrationRequest",
    "run_top_market_cap_registration",
]
