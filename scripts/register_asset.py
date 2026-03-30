from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.assets import (
    build_spot_registration_plan_for_symbols,
    build_usdm_futures_registration_plan_for_symbols,
    register_binance_spot_assets,
    register_binance_usdm_futures_assets,
    resolve_binance_spot_registration_plan,
    resolve_binance_usdm_futures_registration_plan,
)
from src.market_universe import (
    build_top_market_cap_asset_category_unique_identifier,
    resolve_top_market_cap_spot_universe,
    resolve_top_market_cap_usdm_universe,
    sync_top_market_cap_asset_category,
)

SPOT_ASSET_CLASS = "spot"
USDM_FUTURE_ASSET_CLASS = "usdm-future"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Register Binance assets for the top-N market-cap universe using the persisted "
            "market-cap state artifact by default."
        ),
    )
    parser.add_argument(
        "--asset-class",
        choices=[SPOT_ASSET_CLASS, USDM_FUTURE_ASSET_CLASS],
        default=SPOT_ASSET_CLASS,
        help="Asset family to register.",
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=100,
        help="Number of market-cap symbols to consider before Binance market-specific filtering.",
    )
    parser.add_argument(
        "--quote-asset",
        default="USDT",
        help="Quote asset used to restrict both spot pairs and USDM futures pairs.",
    )
    parser.add_argument(
        "--attach-pricing-details",
        action="store_true",
        help="Attach the connector-owned pricing configuration after asset creation.",
    )
    parser.add_argument(
        "--force-refresh-top-n-market-cap-state",
        action="store_true",
        help=(
            "Refresh the top-N market-cap state from Binance and overwrite the artifact before "
            "registration. By default the script reads the current artifact instead of scraping Binance."
        ),
    )
    return parser


def _run_spot_registration(args) -> None:
    category_unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=args.top_n,
        asset_type=SPOT_ASSET_CLASS,
    )
    selection = resolve_top_market_cap_spot_universe(
        top_n=args.top_n,
        quote_asset=args.quote_asset,
        force_refresh_market_cap_state=args.force_refresh_top_n_market_cap_state,
    )
    selection = selection.selection
    selected_symbols = selection.selected_symbols
    missing_market_cap_symbols = selection.missing_market_cap_symbols
    if not selected_symbols:
        category = sync_top_market_cap_asset_category(
            top_n=args.top_n,
            asset_type=SPOT_ASSET_CLASS,
            asset_ids=[],
        )
        print("Planned Binance SPOT registration")
        print(
            json.dumps(
                {
                    "asset_class": SPOT_ASSET_CLASS,
                    "requested_top_n": args.top_n,
                    "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
                    "asset_category_unique_identifier": category.unique_identifier,
                    "asset_category_asset_ids": category.asset_ids,
                    "matched_base_assets": [],
                    "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
                    "existing_currencies": {},
                    "currencies_to_create": [],
                    "existing_spot_pairs": {},
                    "spot_pairs_to_create": [],
                },
                indent=2,
                sort_keys=True,
            )
        )
        print(
            f"No {args.quote_asset.upper()} Binance SPOT pairs matched the selected top-{args.top_n} "
            "market-cap universe."
        )
        return

    plan = build_spot_registration_plan_for_symbols(selected_symbols)
    registration_resolution = resolve_binance_spot_registration_plan(plan)

    matched_base_assets = [spot_pair.base_asset_symbol for spot_pair in plan.spot_pairs]
    currency_payloads = [
        asset.to_mainsequence_payload()
        for asset in registration_resolution.missing_currencies
    ]

    print("Planned Binance SPOT registration")
    print(json.dumps({**plan.summary(), **registration_resolution.summary()}, indent=2, sort_keys=True))
    print(f"Requested top-N market-cap assets: {args.top_n}")
    print(f"Market-cap source refreshed: {args.force_refresh_top_n_market_cap_state}")
    print(f"Target asset category: {category_unique_identifier}")
    print(f"Matched {args.quote_asset.upper()} spot pairs: {len(plan.spot_pairs)}")
    print("Existing currencies:")
    for unique_identifier, asset_id in registration_resolution.existing_currency_ids_by_unique_identifier.items():
        print(f"  - {unique_identifier} (id={asset_id})")
    print("Currencies to create:")
    for asset in registration_resolution.missing_currencies:
        print(f"  - {asset.unique_identifier}")
    print("Existing spot pairs:")
    for unique_identifier, asset_id in registration_resolution.existing_spot_pair_ids_by_unique_identifier.items():
        print(f"  - {unique_identifier} (id={asset_id})")
    print("Spot pairs to create:")
    for asset in registration_resolution.missing_spot_pairs:
        print(f"  - {asset.unique_identifier}")
    print(
        json.dumps(
            {
                "asset_class": SPOT_ASSET_CLASS,
                "requested_top_n": args.top_n,
                "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
                "asset_category_unique_identifier": category_unique_identifier,
                "matched_base_assets": matched_base_assets,
                "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
                "existing_currencies": registration_resolution.existing_currency_ids_by_unique_identifier,
                "currencies_to_create": currency_payloads,
                "existing_spot_pairs": registration_resolution.existing_spot_pair_ids_by_unique_identifier,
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
            indent=2,
            sort_keys=True,
        )
    )
    print("Executing registration against MainSequence...")
    results = register_binance_spot_assets(
        plan=plan,
        attach_pricing_details=args.attach_pricing_details,
        registration_resolution=registration_resolution,
    )
    category = sync_top_market_cap_asset_category(
        top_n=args.top_n,
        asset_type=SPOT_ASSET_CLASS,
        asset_ids=[results["spot_pairs"][spot_pair.unique_identifier].id for spot_pair in plan.spot_pairs],
    )
    print(
        json.dumps(
            {
                "asset_class": SPOT_ASSET_CLASS,
                "requested_top_n": args.top_n,
                "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
                "asset_category_unique_identifier": category.unique_identifier,
                "asset_category_asset_ids": category.asset_ids,
                "matched_base_assets": matched_base_assets,
                "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
                "resolved_currencies": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["currencies"].items()
                },
                "resolved_spot_pairs": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["spot_pairs"].items()
                },
                "existing_currencies": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["existing_currencies"].items()
                },
                "existing_spot_pairs": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["existing_spot_pairs"].items()
                },
                "created_currencies": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["created_currencies"].items()
                },
                "created_spot_pairs": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["created_spot_pairs"].items()
                },
            },
            indent=2,
            sort_keys=True,
        )
    )


def _run_usdm_future_registration(args) -> None:
    category_unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=args.top_n,
        asset_type=USDM_FUTURE_ASSET_CLASS,
    )
    universe = resolve_top_market_cap_usdm_universe(
        top_n=args.top_n,
        quote_asset=args.quote_asset,
        force_refresh_market_cap_state=args.force_refresh_top_n_market_cap_state,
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
        category = sync_top_market_cap_asset_category(
            top_n=args.top_n,
            asset_type=USDM_FUTURE_ASSET_CLASS,
            asset_ids=[],
        )
        print("Planned Binance USDM futures registration")
        print(
            json.dumps(
                {
                    "asset_class": USDM_FUTURE_ASSET_CLASS,
                    "requested_top_n": args.top_n,
                    "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
                    "asset_category_unique_identifier": category.unique_identifier,
                    "asset_category_asset_ids": category.asset_ids,
                    "matched_top_market_cap_spot_pairs": matched_spot_pairs,
                    "matched_trading_usdm_future_pairs": [],
                    "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
                    "missing_top_spot_pairs_without_trading_usdm_future": (
                        missing_top_spot_pairs_without_trading_future
                    ),
                    "existing_currencies": {},
                    "currencies_to_create": [],
                    "existing_perpetuals": {},
                    "perpetuals_to_create": [],
                },
                indent=2,
                sort_keys=True,
            )
        )
        print(
            f"No trading {args.quote_asset.upper()} Binance USDM perpetuals matched the selected "
            f"top-{args.top_n} spot universe."
        )
        return

    plan = build_usdm_futures_registration_plan_for_symbols(
        selected_perpetual_symbols,
        futures_exchange_info=futures_exchange_info,
        spot_exchange_info=spot_exchange_info,
    )
    registration_resolution = resolve_binance_usdm_futures_registration_plan(plan)

    matched_spot_pairs = [symbol.display_symbol for symbol in selected_spot_symbols]
    matched_future_pairs = [perpetual.display_symbol for perpetual in selected_perpetual_symbols]
    currency_payloads = [
        asset.to_mainsequence_payload()
        for asset in registration_resolution.missing_currencies
    ]

    print("Planned Binance USDM futures registration")
    print(json.dumps({**plan.summary(), **registration_resolution.summary()}, indent=2, sort_keys=True))
    print(f"Requested top-N market-cap assets: {args.top_n}")
    print(f"Market-cap source refreshed: {args.force_refresh_top_n_market_cap_state}")
    print(f"Target asset category: {category_unique_identifier}")
    print(f"Matched {args.quote_asset.upper()} top-market-cap spot pairs: {len(selected_spot_symbols)}")
    print(f"Matched trading USDM futures pairs: {len(selected_perpetual_symbols)}")
    print("Existing futures currencies:")
    for unique_identifier, asset_id in registration_resolution.existing_currency_ids_by_unique_identifier.items():
        print(f"  - {unique_identifier} (id={asset_id})")
    print("Futures currencies to create:")
    for asset in registration_resolution.missing_currencies:
        print(f"  - {asset.unique_identifier}")
    print("Existing USDM perpetuals:")
    for unique_identifier, asset_id in registration_resolution.existing_perpetual_ids_by_unique_identifier.items():
        print(f"  - {unique_identifier} (id={asset_id})")
    print("USDM perpetuals to create:")
    for asset in registration_resolution.missing_perpetuals:
        print(f"  - {asset.unique_identifier}")
    print(
        json.dumps(
            {
                "asset_class": USDM_FUTURE_ASSET_CLASS,
                "requested_top_n": args.top_n,
                "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
                "asset_category_unique_identifier": category_unique_identifier,
                "matched_top_market_cap_spot_pairs": matched_spot_pairs,
                "matched_trading_usdm_future_pairs": matched_future_pairs,
                "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
                "missing_top_spot_pairs_without_trading_usdm_future": (
                    missing_top_spot_pairs_without_trading_future
                ),
                "existing_currencies": registration_resolution.existing_currency_ids_by_unique_identifier,
                "currencies_to_create": currency_payloads,
                "existing_perpetuals": registration_resolution.existing_perpetual_ids_by_unique_identifier,
                "perpetuals_to_create": [
                    {
                        "unique_identifier": perpetual.unique_identifier,
                        "base_asset_unique_identifier": perpetual.base_asset_unique_identifier,
                        "quote_asset_unique_identifier": perpetual.quote_asset_unique_identifier,
                        "margin_asset_unique_identifier": perpetual.margin_asset_unique_identifier,
                        "spot_reference_unique_identifier": perpetual.spot_reference_unique_identifier,
                        "pricing_configuration": perpetual.pricing_configuration.model_dump(
                            mode="json",
                            exclude_none=True,
                        ),
                    }
                    for perpetual in registration_resolution.missing_perpetuals
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )
    print("Executing registration against MainSequence...")
    results = register_binance_usdm_futures_assets(
        plan=plan,
        attach_pricing_details=args.attach_pricing_details,
        registration_resolution=registration_resolution,
    )
    category = sync_top_market_cap_asset_category(
        top_n=args.top_n,
        asset_type=USDM_FUTURE_ASSET_CLASS,
        asset_ids=[
            results["perpetuals"][perpetual.unique_identifier].id
            for perpetual in plan.perpetuals
        ],
    )
    print(
        json.dumps(
            {
                "asset_class": USDM_FUTURE_ASSET_CLASS,
                "requested_top_n": args.top_n,
                "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
                "asset_category_unique_identifier": category.unique_identifier,
                "asset_category_asset_ids": category.asset_ids,
                "matched_top_market_cap_spot_pairs": matched_spot_pairs,
                "matched_trading_usdm_future_pairs": matched_future_pairs,
                "missing_top_market_cap_symbols_without_spot_pair": missing_market_cap_symbols,
                "missing_top_spot_pairs_without_trading_usdm_future": (
                    missing_top_spot_pairs_without_trading_future
                ),
                "resolved_currencies": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["currencies"].items()
                },
                "resolved_perpetuals": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["perpetuals"].items()
                },
                "existing_currencies": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["existing_currencies"].items()
                },
                "existing_perpetuals": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["existing_perpetuals"].items()
                },
                "created_currencies": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["created_currencies"].items()
                },
                "created_perpetuals": {
                    unique_identifier: asset.id
                    for unique_identifier, asset in results["created_perpetuals"].items()
                },
            },
            indent=2,
            sort_keys=True,
        )
    )


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.asset_class == SPOT_ASSET_CLASS:
        _run_spot_registration(args)
        return

    if args.asset_class == USDM_FUTURE_ASSET_CLASS:
        _run_usdm_future_registration(args)
        return

    raise ValueError(f"Unsupported asset class: {args.asset_class!r}")


if __name__ == "__main__":
    main()
