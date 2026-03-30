from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _load_repo_env() -> None:
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_repo_env()

import mainsequence.client as msc

from src.assets import (
    build_spot_pair_unique_identifier,
    build_usdm_perpetual_unique_identifier,
)
from src.data_nodes import BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode
from src.market_universe import (
    TopMarketCapSpotSelection,
    TopMarketCapUsdmSelection,
    build_top_market_cap_asset_category_unique_identifier,
    resolve_top_market_cap_spot_universe,
    resolve_top_market_cap_usdm_universe,
    sync_top_market_cap_asset_category,
)

SPOT_ASSET_CLASS = "spot"
USDM_FUTURE_ASSET_CLASS = "usdm-future"
DAILY_TRADE_BAR_FREQUENCY_ID = "1d"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Build and run Binance daily trade-bar DataNodes for the top-N market-cap universe. "
            "Daily bars from trades are implemented with BinanceTradeTimeBarsNode(frequency_id='1d')."
        ),
    )
    parser.add_argument(
        "--asset-class",
        choices=[SPOT_ASSET_CLASS, USDM_FUTURE_ASSET_CLASS],
        default=SPOT_ASSET_CLASS,
        help="Asset family used to build the daily trade-bar DataNode configuration.",
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=10,
        help="Number of market-cap symbols to consider before market-specific filtering.",
    )
    parser.add_argument(
        "--quote-asset",
        default="USDT",
        help="Quote asset used to restrict both spot pairs and USDM futures pairs.",
    )
    parser.add_argument(
        "--force-refresh-top-n-market-cap-state",
        action="store_true",
        help="Refresh the market-cap artifact from Binance before building the DataNode universe.",
    )
    parser.add_argument(
        "--hash-namespace",
        default=None,
        help="Optional hash namespace used to isolate the DataNode run.",
    )
    parser.add_argument(
        "--force-update",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Force one DataNode update cycle even if no new range is detected.",
    )
    return parser


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _query_existing_asset_ids(unique_identifiers: list[str]) -> dict[str, int]:
    if not unique_identifiers:
        return {}

    assets = msc.Asset.query(
        unique_identifier__in=unique_identifiers,
        per_page=min(500, len(unique_identifiers)),
    )
    return {asset.unique_identifier: asset.id for asset in assets}


def _build_spot_unique_identifiers(selection: TopMarketCapSpotSelection) -> list[str]:
    return _dedupe_preserve_order(
        [
            build_spot_pair_unique_identifier(symbol.base_asset, symbol.quote_asset)
            for symbol in selection.selected_symbols
        ]
    )


def _build_usdm_unique_identifiers(selection: TopMarketCapUsdmSelection) -> list[str]:
    return _dedupe_preserve_order(
        [
            build_usdm_perpetual_unique_identifier(symbol.base_asset, symbol.quote_asset)
            for symbol in selection.selected_perpetual_symbols
        ]
    )


def _build_spot_node(args) -> tuple[BinanceTradeTimeBarsNode | None, dict]:
    selection = resolve_top_market_cap_spot_universe(
        top_n=args.top_n,
        quote_asset=args.quote_asset,
        force_refresh_market_cap_state=args.force_refresh_top_n_market_cap_state,
    )
    selection = selection.selection
    unique_identifiers = _build_spot_unique_identifiers(selection)
    existing_assets = _query_existing_asset_ids(unique_identifiers)
    missing_registered_assets = [
        unique_identifier
        for unique_identifier in unique_identifiers
        if unique_identifier not in existing_assets
    ]
    category_unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=args.top_n,
        asset_type=SPOT_ASSET_CLASS,
    )

    summary = {
        "asset_class": SPOT_ASSET_CLASS,
        "top_n": args.top_n,
        "quote_asset": args.quote_asset.upper(),
        "frequency_id": DAILY_TRADE_BAR_FREQUENCY_ID,
        "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
        "hash_namespace": args.hash_namespace,
        "matched_spot_pairs": [symbol.display_symbol for symbol in selection.selected_symbols],
        "missing_top_market_cap_symbols_without_spot_pair": selection.missing_market_cap_symbols,
        "asset_category_unique_identifier": category_unique_identifier,
        "resolved_asset_unique_identifiers": unique_identifiers,
        "registered_asset_ids": existing_assets,
        "missing_registered_assets": missing_registered_assets,
    }
    if not unique_identifiers:
        category = sync_top_market_cap_asset_category(
            top_n=args.top_n,
            asset_type=SPOT_ASSET_CLASS,
            asset_ids=[],
        )
        summary["asset_category_asset_ids"] = category.asset_ids
        return None, summary
    if missing_registered_assets:
        raise RuntimeError(
            "The Binance SPOT daily trade-bar universe includes assets that are not registered in "
            f"MainSequence: {missing_registered_assets!r}. Register them first."
        )

    category = sync_top_market_cap_asset_category(
        top_n=args.top_n,
        asset_type=SPOT_ASSET_CLASS,
        asset_ids=[existing_assets[unique_identifier] for unique_identifier in unique_identifiers],
    )
    summary["asset_category_asset_ids"] = category.asset_ids
    config = BinanceTradeTimeBarsConfig(
        frequency_id=DAILY_TRADE_BAR_FREQUENCY_ID,
        asset_category_unique_identifier=category.unique_identifier,
    )
    node = BinanceTradeTimeBarsNode(config=config, hash_namespace=args.hash_namespace)
    return node, summary


def _build_usdm_node(args) -> tuple[BinanceTradeTimeBarsNode | None, dict]:
    selection = resolve_top_market_cap_usdm_universe(
        top_n=args.top_n,
        quote_asset=args.quote_asset,
        force_refresh_market_cap_state=args.force_refresh_top_n_market_cap_state,
    )
    selection = selection.selection
    unique_identifiers = _build_usdm_unique_identifiers(selection)
    existing_assets = _query_existing_asset_ids(unique_identifiers)
    missing_registered_assets = [
        unique_identifier
        for unique_identifier in unique_identifiers
        if unique_identifier not in existing_assets
    ]
    category_unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=args.top_n,
        asset_type=USDM_FUTURE_ASSET_CLASS,
    )

    summary = {
        "asset_class": USDM_FUTURE_ASSET_CLASS,
        "top_n": args.top_n,
        "quote_asset": args.quote_asset.upper(),
        "frequency_id": DAILY_TRADE_BAR_FREQUENCY_ID,
        "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
        "hash_namespace": args.hash_namespace,
        "matched_top_market_cap_spot_pairs": [
            symbol.display_symbol for symbol in selection.selected_spot_symbols
        ],
        "matched_trading_usdm_future_pairs": [
            symbol.display_symbol for symbol in selection.selected_perpetual_symbols
        ],
        "missing_top_market_cap_symbols_without_spot_pair": selection.missing_market_cap_symbols,
        "missing_top_spot_pairs_without_trading_usdm_future": (
            selection.missing_top_spot_pairs_without_trading_future
        ),
        "asset_category_unique_identifier": category_unique_identifier,
        "resolved_asset_unique_identifiers": unique_identifiers,
        "registered_asset_ids": existing_assets,
        "missing_registered_assets": missing_registered_assets,
    }
    if not unique_identifiers:
        category = sync_top_market_cap_asset_category(
            top_n=args.top_n,
            asset_type=USDM_FUTURE_ASSET_CLASS,
            asset_ids=[],
        )
        summary["asset_category_asset_ids"] = category.asset_ids
        return None, summary
    if missing_registered_assets:
        raise RuntimeError(
            "The Binance USDM daily trade-bar universe includes assets that are not registered in "
            f"MainSequence: {missing_registered_assets!r}. Register them first."
        )

    category = sync_top_market_cap_asset_category(
        top_n=args.top_n,
        asset_type=USDM_FUTURE_ASSET_CLASS,
        asset_ids=[existing_assets[unique_identifier] for unique_identifier in unique_identifiers],
    )
    summary["asset_category_asset_ids"] = category.asset_ids
    config = BinanceTradeTimeBarsConfig(
        frequency_id=DAILY_TRADE_BAR_FREQUENCY_ID,
        asset_category_unique_identifier=category.unique_identifier,
    )
    node = BinanceTradeTimeBarsNode(config=config, hash_namespace=args.hash_namespace)
    return node, summary


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.asset_class == SPOT_ASSET_CLASS:
        node, summary = _build_spot_node(args)
    elif args.asset_class == USDM_FUTURE_ASSET_CLASS:
        node, summary = _build_usdm_node(args)
    else:
        raise ValueError(f"Unsupported asset class: {args.asset_class!r}")

    print("Planned Binance daily trade-bar DataNode run")
    print(json.dumps(summary, indent=2, sort_keys=True))

    if node is None or not summary["asset_category_asset_ids"]:
        print("No assets matched the selected universe. Nothing to run.")
        return

    print(f"DataNode identifier: {node.get_table_metadata().identifier}")
    print(f"DataNode storage_hash: {node.storage_hash}")
    print(f"DataNode update_hash: {node.update_hash}")
    print("Running DataNode update...")
    result = node.run(debug_mode=True, force_update=args.force_update)
    print(f"Run completed with result type: {type(result).__name__}")
    print(result)


if __name__ == "__main__":
    main()
