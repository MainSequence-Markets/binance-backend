from __future__ import annotations

import argparse
import json

from src.assets import (
    build_single_coinm_registration_plan,
    register_binance_coinm_futures_assets,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Preview or register a single Binance COIN-M contract plus its "
            "futures-venue currency assets as custom MainSequence Assets."
        ),
    )
    parser.add_argument(
        "--contract",
        default="BTCUSD_PERP",
        help="Binance COIN-M selector, for example BTCUSD_PERP, BTCUSD_260626, or BTC/USD_PERP.",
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

    plan = build_single_coinm_registration_plan(args.contract)
    currency_payloads = [asset.to_mainsequence_payload() for asset in plan.currencies]
    if plan.perpetuals:
        contract = plan.perpetuals[0]
    else:
        contract = plan.delivery_futures[0]

    print("Planned Binance COIN-M futures registration")
    print(json.dumps(plan.summary(), indent=2, sort_keys=True))
    print(f"Contract: {contract.unique_identifier}")
    print("Currencies:")
    for asset in plan.currencies:
        print(f"  - {asset.unique_identifier}")

    if not args.execute:
        preview = {
            "currencies": currency_payloads,
            "contract": {
                "unique_identifier": contract.unique_identifier,
                "base_asset_unique_identifier": contract.base_asset_unique_identifier,
                "quote_asset_unique_identifier": contract.quote_asset_unique_identifier,
                "margin_asset_unique_identifier": contract.margin_asset_unique_identifier,
                "pricing_configuration": contract.pricing_configuration.model_dump(
                    mode="json",
                    exclude_none=True,
                ),
            },
        }
        print("Dry run only. Pass --execute to register these assets.")
        print(json.dumps(preview, indent=2, sort_keys=True))
        return

    print("Executing registration against MainSequence...")
    results = register_binance_coinm_futures_assets(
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
    created_delivery_futures = {
        unique_identifier: asset.id
        for unique_identifier, asset in results["delivery_futures"].items()
    }
    print(
        json.dumps(
            {
                "currencies": created_currencies,
                "perpetuals": created_perpetuals,
                "delivery_futures": created_delivery_futures,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
