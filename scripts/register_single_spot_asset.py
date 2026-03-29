from __future__ import annotations

import argparse
import json

from src.assets import (
    build_spot_registration_plan_for_symbols,
    fetch_binance_spot_exchange_info,
    load_binance_spot_symbols,
    register_binance_spot_assets,
)
from src.extractors.market_cap import extract_market_cap_symbols


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Register Binance SPOT pairs for the top-N market-cap assets, filtered to USDT quotes."
        ),
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=100,
        help="Number of market-cap symbols to consider before filtering to Binance SPOT USDT pairs.",
    )
    parser.add_argument(
        "--attach-pricing-details",
        action="store_true",
        help="Attach the connector-owned pricing configuration after asset creation.",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    market_cap_entries = extract_market_cap_symbols(top_n=args.top_n)
    market_cap_rank_by_symbol = {
        entry.symbol.upper(): entry.rank for entry in market_cap_entries
    }
    exchange_info = fetch_binance_spot_exchange_info()
    spot_symbols = load_binance_spot_symbols(exchange_info)
    selected_symbols = [
        symbol
        for symbol in spot_symbols
        if symbol.quote_asset.upper() == "USDT"
        and symbol.base_asset.upper() in market_cap_rank_by_symbol
    ]
    selected_symbols.sort(key=lambda symbol: market_cap_rank_by_symbol[symbol.base_asset.upper()])
    plan = build_spot_registration_plan_for_symbols(selected_symbols)

    currency_payloads = [asset.to_mainsequence_payload() for asset in plan.currencies]
    matched_base_assets = [spot_pair.base_asset_symbol for spot_pair in plan.spot_pairs]
    missing_symbols = [
        entry.symbol
        for entry in market_cap_entries
        if entry.symbol.upper() not in {symbol.base_asset.upper() for symbol in selected_symbols}
    ]

    print("Planned Binance SPOT registration")
    print(json.dumps(plan.summary(), indent=2, sort_keys=True))
    print(f"Requested top-N market-cap assets: {args.top_n}")
    print(f"Matched USDT spot pairs: {len(plan.spot_pairs)}")
    print("Currencies:")
    for asset in plan.currencies:
        print(f"  - {asset.unique_identifier}")
    print("Spot pairs:")
    for asset in plan.spot_pairs:
        print(f"  - {asset.unique_identifier}")
    print(
        json.dumps(
            {
                "requested_top_n": args.top_n,
                "matched_base_assets": matched_base_assets,
                "missing_top_market_cap_symbols_without_usdt_pair": missing_symbols,
                "currencies": currency_payloads,
                "spot_pairs": [
                    {
                        "unique_identifier": spot_pair.unique_identifier,
                        "base_asset_unique_identifier": spot_pair.base_asset_unique_identifier,
                        "quote_asset_unique_identifier": spot_pair.quote_asset_unique_identifier,
                        "pricing_configuration": spot_pair.pricing_configuration.model_dump(
                            mode="json",
                            exclude_none=True,
                        ),
                    }
                    for spot_pair in plan.spot_pairs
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
    )
    created_currencies = {
        unique_identifier: asset.id
        for unique_identifier, asset in results["currencies"].items()
    }
    created_spot_pairs = {
        unique_identifier: asset.id
        for unique_identifier, asset in results["spot_pairs"].items()
    }
    print(
        json.dumps(
            {
                "requested_top_n": args.top_n,
                "matched_base_assets": matched_base_assets,
                "missing_top_market_cap_symbols_without_usdt_pair": missing_symbols,
                "currencies": created_currencies,
                "spot_pairs": created_spot_pairs,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
