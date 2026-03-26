from __future__ import annotations

import argparse
import json

from src.assets import (
    build_single_usdm_perpetual_registration_plan,
    register_binance_usdm_futures_assets,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Preview or register a single Binance USDM perpetual contract plus its "
            "futures-venue currency assets as custom MainSequence Assets."
        ),
    )
    parser.add_argument(
        "--pair",
        default="BTC/USDT",
        help="Binance USDM contract selector, for example BTC/USDT or BTCUSDT.",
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

    plan = build_single_usdm_perpetual_registration_plan(args.pair)
    currency_payloads = [asset.to_mainsequence_payload() for asset in plan.currencies]
    perpetual = plan.perpetuals[0]

    print("Planned Binance USDM futures registration")
    print(json.dumps(plan.summary(), indent=2, sort_keys=True))
    print(f"Perpetual: {perpetual.unique_identifier}")
    print("Currencies:")
    for asset in plan.currencies:
        print(f"  - {asset.unique_identifier}")

    if not args.execute:
        preview = {
            "currencies": currency_payloads,
            "perpetual": {
                "unique_identifier": perpetual.unique_identifier,
                "base_asset_unique_identifier": perpetual.base_asset_unique_identifier,
                "quote_asset_unique_identifier": perpetual.quote_asset_unique_identifier,
                "margin_asset_unique_identifier": perpetual.margin_asset_unique_identifier,
                "spot_reference_unique_identifier": perpetual.spot_reference_unique_identifier,
                "pricing_configuration": perpetual.pricing_configuration.model_dump(
                    mode="json",
                    exclude_none=True,
                ),
            },
        }
        print("Dry run only. Pass --execute to register these assets.")
        print(json.dumps(preview, indent=2, sort_keys=True))
        return

    print("Executing registration against MainSequence...")
    results = register_binance_usdm_futures_assets(
        plan=plan,
        attach_pricing_details=args.attach_pricing_details,
    )
    created_currencies = {
        unique_identifier: asset.id
        for unique_identifier, asset in results["currencies"].items()
    }
    created_perpetuals = {
        unique_identifier: asset.id
        for unique_identifier, asset in results["perpetuals"].items()
    }
    print(
        json.dumps(
            {
                "currencies": created_currencies,
                "perpetuals": created_perpetuals,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
