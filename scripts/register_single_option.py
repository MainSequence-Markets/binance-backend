from __future__ import annotations

import argparse
import json

from src.assets import (
    build_single_option_registration_plan,
    register_binance_options_assets,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Preview or register a single Binance option contract plus its "
            "options-venue currency assets as custom MainSequence Assets."
        ),
    )
    parser.add_argument(
        "--symbol",
        default=None,
        help=(
            "Binance option symbol, for example BTC-260327-100000-C. "
            "If omitted, the script uses the first active contract from exchangeInfo."
        ),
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

    plan = build_single_option_registration_plan(args.symbol)
    currency_payloads = [asset.to_mainsequence_payload() for asset in plan.currencies]
    option = plan.options[0]

    print("Planned Binance options registration")
    print(json.dumps(plan.summary(), indent=2, sort_keys=True))
    print(f"Option: {option.unique_identifier}")
    print("Currencies:")
    for asset in plan.currencies:
        print(f"  - {asset.unique_identifier}")

    if not args.execute:
        preview = {
            "currencies": currency_payloads,
            "option": {
                "unique_identifier": option.unique_identifier,
                "base_asset_unique_identifier": option.base_asset_unique_identifier,
                "quote_asset_unique_identifier": option.quote_asset_unique_identifier,
                "settle_asset_unique_identifier": option.settle_asset_unique_identifier,
                "underlying_spot_reference_unique_identifier": option.underlying_spot_reference_unique_identifier,
                "pricing_configuration": option.pricing_configuration.model_dump(
                    mode="json",
                    exclude_none=True,
                ),
            },
        }
        print("Dry run only. Pass --execute to register these assets.")
        print(json.dumps(preview, indent=2, sort_keys=True))
        return

    print("Executing registration against MainSequence...")
    results = register_binance_options_assets(
        plan=plan,
        attach_pricing_details=args.attach_pricing_details,
    )
    created_currencies = {
        unique_identifier: asset.id
        for unique_identifier, asset in results["currencies"].items()
    }
    created_options = {
        unique_identifier: asset.id
        for unique_identifier, asset in results["options"].items()
    }
    print(
        json.dumps(
            {
                "currencies": created_currencies,
                "options": created_options,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
