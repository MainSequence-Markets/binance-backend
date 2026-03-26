from __future__ import annotations

import argparse
import json

from src.assets import (
    build_single_spot_pair_registration_plan,
    register_binance_spot_assets,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Preview or register a single Binance SPOT pair plus its two currency assets as custom MainSequence Assets."
        ),
    )
    parser.add_argument(
        "--pair",
        default="BTC/USDT",
        help="Binance SPOT pair selector, for example BTC/USDT or BTCUSDT.",
    )
    parser.add_argument(
        "--attach-pricing-details",
        action="store_true",
        help="Attach the connector-owned pricing configuration after asset creation.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually call the MainSequence backend. Without this flag the script only previews payloads.",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    plan = build_single_spot_pair_registration_plan(args.pair)
    currency_payloads = [asset.to_mainsequence_payload() for asset in plan.currencies]
    spot_pair = plan.spot_pairs[0]

    print("Planned Binance SPOT registration")
    print(json.dumps(plan.summary(), indent=2, sort_keys=True))
    print(f"Pair: {spot_pair.unique_identifier}")
    print("Currencies:")
    for asset in plan.currencies:
        print(f"  - {asset.unique_identifier}")

    if not args.execute:
        preview = {
            "currencies": currency_payloads,
            "spot_pair": {
                "unique_identifier": spot_pair.unique_identifier,
                "base_asset_unique_identifier": spot_pair.base_asset_unique_identifier,
                "quote_asset_unique_identifier": spot_pair.quote_asset_unique_identifier,
                "pricing_configuration": spot_pair.pricing_configuration.model_dump(
                    mode="json",
                    exclude_none=True,
                ),
            },
        }
        print("Dry run only. Pass --execute to register these assets.")
        print(json.dumps(preview, indent=2, sort_keys=True))
        return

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
                "currencies": created_currencies,
                "spot_pairs": created_spot_pairs,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
