from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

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

from mainsequence import logger
from src.binance_raw_locations import (
    SPOT_SOURCE_KIND,
    USDM_PERPETUAL_SOURCE_KIND,
    build_daily_date_range,
    kline_processing_chunks,
    kline_relative_location,
    normalize_binance_symbol_input,
    trade_processing_chunks,
    trade_relative_location,
)
from src.binance_raw_storage import MissingRawFile, sync_raw_location_to_mirror
from src.market_universe import (
    resolve_top_market_cap_spot_universe,
    resolve_top_market_cap_usdm_universe,
)
from src.settings import BINANCE_RAW_FILE_MIRROR_ROOT_ENV

SPOT_ASSET_CLASS = "spot"
USDM_FUTURE_ASSET_CLASS = "usdm-future"
BOTH_ASSET_CLASS = "both"
TRADES_DATA_KIND = "trades"
KLINES_DATA_KIND = "klines"
DEFAULT_KLINE_FREQUENCY_ID = "1d"
DEFAULT_TOP_N = 100
DEFAULT_QUOTE_ASSET = "USDT"
DEFAULT_START_DATE = "2018-01-01"
UTC = dt.timezone.utc


@dataclass(frozen=True)
class AssetClassSymbolSelection:
    asset_class: str
    symbols: list[str]
    selection_summary: dict[str, object]


def _log_symbol_selection(
    *,
    asset_class: str,
    selection_source: str,
    symbols: list[str],
    top_n: int | None = None,
    quote_asset: str | None = None,
) -> None:
    logger.info(
        "Resolved raw sync symbols",
        asset_class=asset_class,
        selection_source=selection_source,
        symbol_count=len(symbols),
        symbols=symbols,
        top_n=top_n,
        quote_asset=quote_asset,
    )


def _default_end_date() -> str:
    return (dt.datetime.now(UTC).date() - dt.timedelta(days=1)).isoformat()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Download raw Binance trade or kline zip files and store them in a configured "
            "local or S3-compatible mirror without running a DataNode."
        ),
    )
    parser.add_argument(
        "--asset-class",
        choices=[SPOT_ASSET_CLASS, USDM_FUTURE_ASSET_CLASS, BOTH_ASSET_CLASS],
        default=BOTH_ASSET_CLASS,
        help=(
            "Market family used to resolve the Binance Vision raw-file path structure. "
            "Use 'both' to sync spot and USD-M futures in one run."
        ),
    )
    parser.add_argument(
        "--data-kind",
        choices=[TRADES_DATA_KIND, KLINES_DATA_KIND],
        default=TRADES_DATA_KIND,
        help="Raw Binance file family to sync.",
    )
    parser.add_argument(
        "--symbols",
        nargs="+",
        default=None,
        help=(
            "Optional Binance symbols such as BTCUSDT or ETHUSDT. When omitted, the script "
            "resolves symbols from the top-N market-cap universe for the selected asset class."
        ),
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=DEFAULT_TOP_N,
        help="Market-cap universe size to use when --symbols is omitted.",
    )
    parser.add_argument(
        "--quote-asset",
        default=DEFAULT_QUOTE_ASSET,
        help="Quote asset used to filter the top-N spot and USD-M futures universes.",
    )
    parser.add_argument(
        "--force-refresh-top-n-market-cap-state",
        action="store_true",
        help=(
            "Refresh the persisted market-cap state from Binance before resolving symbols. "
            "By default the current artifact-backed state is reused."
        ),
    )
    parser.add_argument(
        "--start-date",
        default=DEFAULT_START_DATE,
        help="Inclusive UTC start date in YYYY-MM-DD format.",
    )
    parser.add_argument(
        "--end-date",
        default=_default_end_date(),
        help="Inclusive UTC end date in YYYY-MM-DD format.",
    )
    parser.add_argument(
        "--frequency-id",
        default=None,
        help=(
            "Kline interval for --data-kind klines, for example 1m, 1h, or 1d. "
            "Defaults to 1d in kline mode."
        ),
    )
    parser.add_argument(
        "--destination-root",
        default=os.environ.get(BINANCE_RAW_FILE_MIRROR_ROOT_ENV),
        help=(
            "Destination mirror root. Defaults to BINANCE_RAW_FILE_MIRROR_ROOT from the environment. "
            "Supported values are local paths, file:// paths, and s3://bucket[/prefix] roots."
        ),
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=4,
        help="Maximum concurrent download/upload workers.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the planned sync work without downloading or uploading files.",
    )
    return parser


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _asset_classes_for_request(asset_class: str) -> list[str]:
    if asset_class == BOTH_ASSET_CLASS:
        return [SPOT_ASSET_CLASS, USDM_FUTURE_ASSET_CLASS]
    return [asset_class]


def _source_kind_for_asset_class(asset_class: str) -> str:
    if asset_class == SPOT_ASSET_CLASS:
        return SPOT_SOURCE_KIND
    if asset_class == USDM_FUTURE_ASSET_CLASS:
        return USDM_PERPETUAL_SOURCE_KIND
    raise ValueError(f"Unsupported asset class: {asset_class!r}")


def _resolve_asset_class_symbols(args) -> list[AssetClassSymbolSelection]:
    requested_asset_classes = _asset_classes_for_request(args.asset_class)
    if args.symbols:
        explicit_symbols = _dedupe_preserve_order(
            [normalize_binance_symbol_input(symbol) for symbol in args.symbols]
        )
        for asset_class in requested_asset_classes:
            _log_symbol_selection(
                asset_class=asset_class,
                selection_source="explicit_symbols",
                symbols=explicit_symbols,
            )
        return [
            AssetClassSymbolSelection(
                asset_class=asset_class,
                symbols=explicit_symbols,
                selection_summary={
                    "asset_class": asset_class,
                    "selection_source": "explicit_symbols",
                    "symbols": explicit_symbols,
                },
            )
            for asset_class in requested_asset_classes
        ]

    selections: list[AssetClassSymbolSelection] = []

    if SPOT_ASSET_CLASS in requested_asset_classes:
        spot_universe = resolve_top_market_cap_spot_universe(
            top_n=args.top_n,
            quote_asset=args.quote_asset,
            force_refresh_market_cap_state=args.force_refresh_top_n_market_cap_state,
        )
        spot_selection = spot_universe.selection
        spot_symbols = _dedupe_preserve_order(
            [normalize_binance_symbol_input(symbol.symbol) for symbol in spot_selection.selected_symbols]
        )
        selections.append(
            AssetClassSymbolSelection(
                asset_class=SPOT_ASSET_CLASS,
                symbols=spot_symbols,
                selection_summary={
                    "asset_class": SPOT_ASSET_CLASS,
                    "selection_source": "top_n_market_cap",
                    "top_n": args.top_n,
                    "quote_asset": args.quote_asset.upper(),
                    "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
                    "matched_spot_pairs": [
                        symbol.display_symbol for symbol in spot_selection.selected_symbols
                    ],
                    "missing_top_market_cap_symbols_without_spot_pair": (
                        spot_selection.missing_market_cap_symbols
                    ),
                    "symbols": spot_symbols,
                },
            )
        )
        _log_symbol_selection(
            asset_class=SPOT_ASSET_CLASS,
            selection_source="top_n_market_cap",
            symbols=spot_symbols,
            top_n=args.top_n,
            quote_asset=args.quote_asset.upper(),
        )

    if USDM_FUTURE_ASSET_CLASS in requested_asset_classes:
        usdm_universe = resolve_top_market_cap_usdm_universe(
            top_n=args.top_n,
            quote_asset=args.quote_asset,
            force_refresh_market_cap_state=args.force_refresh_top_n_market_cap_state,
        )
        usdm_selection = usdm_universe.selection
        usdm_symbols = _dedupe_preserve_order(
            [
                normalize_binance_symbol_input(symbol.symbol)
                for symbol in usdm_selection.selected_perpetual_symbols
            ]
        )
        selections.append(
            AssetClassSymbolSelection(
                asset_class=USDM_FUTURE_ASSET_CLASS,
                symbols=usdm_symbols,
                selection_summary={
                    "asset_class": USDM_FUTURE_ASSET_CLASS,
                    "selection_source": "top_n_market_cap",
                    "top_n": args.top_n,
                    "quote_asset": args.quote_asset.upper(),
                    "market_cap_source_refreshed": args.force_refresh_top_n_market_cap_state,
                    "matched_top_market_cap_spot_pairs": [
                        symbol.display_symbol for symbol in usdm_selection.selected_spot_symbols
                    ],
                    "matched_trading_usdm_future_pairs": [
                        symbol.display_symbol for symbol in usdm_selection.selected_perpetual_symbols
                    ],
                    "missing_top_market_cap_symbols_without_spot_pair": (
                        usdm_selection.missing_market_cap_symbols
                    ),
                    "missing_top_spot_pairs_without_trading_usdm_future": (
                        usdm_selection.missing_top_spot_pairs_without_trading_future
                    ),
                    "symbols": usdm_symbols,
                },
            )
        )
        _log_symbol_selection(
            asset_class=USDM_FUTURE_ASSET_CLASS,
            selection_source="top_n_market_cap",
            symbols=usdm_symbols,
            top_n=args.top_n,
            quote_asset=args.quote_asset.upper(),
        )

    return selections


def _resolved_frequency_id(args) -> str | None:
    if args.data_kind != KLINES_DATA_KIND:
        return None
    return args.frequency_id or DEFAULT_KLINE_FREQUENCY_ID


def _build_locations(args) -> tuple[list[dict[str, str]], list[AssetClassSymbolSelection]]:
    date_range = build_daily_date_range(start_date=args.start_date, end_date=args.end_date)
    items: list[dict[str, str]] = []
    symbol_selections = _resolve_asset_class_symbols(args)
    frequency_id = _resolved_frequency_id(args)

    for selection in symbol_selections:
        source_kind = _source_kind_for_asset_class(selection.asset_class)
        for binance_symbol in selection.symbols:
            if args.data_kind == TRADES_DATA_KIND:
                for chunk in trade_processing_chunks(date_range, limit_update_time=None):
                    location = trade_relative_location(
                        source_kind=source_kind,
                        binance_symbol=binance_symbol,
                        chunk=chunk,
                    )
                    items.append(
                        {
                            "asset_class": selection.asset_class,
                            "symbol": binance_symbol,
                            "relative_path": location.relative_path,
                            "primary_url": location.primary_url,
                            "mirror_relative_paths": location.mirror_relative_paths,
                        }
                    )
                continue

            for chunk_date in kline_processing_chunks(date_range, frequency_id):
                location = kline_relative_location(
                    source_kind=source_kind,
                    binance_symbol=binance_symbol,
                    frequency_id=frequency_id,
                    chunk_date=chunk_date,
                )
                items.append(
                    {
                        "asset_class": selection.asset_class,
                        "symbol": binance_symbol,
                        "relative_path": location.relative_path,
                        "primary_url": location.primary_url,
                        "mirror_relative_paths": location.mirror_relative_paths,
                    }
                )

    return items, symbol_selections


def _sync_item(item: dict[str, str], *, destination_root: str) -> dict:
    from src.binance_raw_locations import BinanceRawLocation

    logger.info(
        "Starting raw file sync",
        asset_class=item["asset_class"],
        symbol=item["symbol"],
        relative_path=item["relative_path"],
        primary_url=item["primary_url"],
        destination_root=destination_root,
    )
    location = BinanceRawLocation(
        relative_path=item["relative_path"],
        primary_url=item["primary_url"],
        csv_filename=Path(item["relative_path"]).name.replace(".zip", ".csv"),
        mirror_relative_paths=tuple(item["mirror_relative_paths"]),
    )
    try:
        result = sync_raw_location_to_mirror(
            location=location,
            destination_root=destination_root,
        )
    except MissingRawFile:
        target_path = (
            location.mirror_relative_paths[0]
            if location.mirror_relative_paths
            else location.relative_path
        )
        logger.warning(
            "Skipping missing Binance raw file",
            asset_class=item["asset_class"],
            symbol=item["symbol"],
            relative_path=item["relative_path"],
            primary_url=item["primary_url"],
            destination_root=destination_root,
        )
        return {
            "asset_class": item["asset_class"],
            "symbol": item["symbol"],
            "relative_path": item["relative_path"],
            "status": "skipped_missing",
            "uploaded_paths": [],
            "skipped_paths": [],
            "target_paths": [target_path],
        }
    except Exception:
        logger.exception(
            "Raw file sync failed",
            asset_class=item["asset_class"],
            symbol=item["symbol"],
            relative_path=item["relative_path"],
            primary_url=item["primary_url"],
            destination_root=destination_root,
        )
        raise
    logger.info(
        "Completed raw file sync",
        asset_class=item["asset_class"],
        symbol=item["symbol"],
        relative_path=item["relative_path"],
        status=result.status,
        uploaded_paths=list(result.uploaded_paths),
        skipped_paths=list(result.skipped_paths),
        destination_root=destination_root,
    )
    return {
        "asset_class": item["asset_class"],
        "symbol": item["symbol"],
        "relative_path": item["relative_path"],
        "status": result.status,
        "uploaded_paths": list(result.uploaded_paths),
        "skipped_paths": list(result.skipped_paths),
        "target_paths": list(result.target_paths),
    }


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.data_kind == TRADES_DATA_KIND and args.frequency_id is not None:
        parser.error("--frequency-id is only valid when --data-kind=klines")
    if not args.destination_root:
        parser.error("--destination-root is required when BINANCE_RAW_FILE_MIRROR_ROOT is not set")

    items, symbol_selections = _build_locations(args)
    frequency_id = _resolved_frequency_id(args)
    summary = {
        "requested_asset_class": args.asset_class,
        "resolved_asset_classes": [selection.asset_class for selection in symbol_selections],
        "data_kind": args.data_kind,
        "destination_root": args.destination_root,
        "frequency_id": frequency_id,
        "start_date": args.start_date,
        "end_date": args.end_date,
        "symbol_resolution_mode": "explicit_symbols" if args.symbols else "top_n_market_cap",
        "top_n": args.top_n if not args.symbols else None,
        "quote_asset": args.quote_asset.upper() if not args.symbols else None,
        "market_cap_source_refreshed": (
            args.force_refresh_top_n_market_cap_state if not args.symbols else False
        ),
        "symbols_by_asset_class": {
            selection.asset_class: selection.symbols for selection in symbol_selections
        },
        "symbol_selection": [
            selection.selection_summary for selection in symbol_selections
        ],
        "planned_files": len(items),
    }

    logger.info(
        "Prepared Binance raw sync plan",
        requested_asset_class=args.asset_class,
        resolved_asset_classes=summary["resolved_asset_classes"],
        data_kind=args.data_kind,
        destination_root=args.destination_root,
        frequency_id=frequency_id,
        start_date=args.start_date,
        end_date=args.end_date,
        planned_files=len(items),
        max_workers=max(1, args.max_workers),
    )

    if args.dry_run:
        logger.info(
            "Dry-run only; no raw files will be downloaded or uploaded",
            planned_files=len(items),
        )
        summary["items"] = items
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0

    worker_count = max(1, args.max_workers)
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        results = list(
            executor.map(
                lambda item: _sync_item(
                    item,
                    destination_root=args.destination_root,
                ),
                items,
            )
        )

    summary["uploaded_files"] = sum(1 for result in results if result["status"] == "uploaded")
    summary["skipped_existing_files"] = sum(
        1 for result in results if result["status"] == "skipped_existing"
    )
    summary["skipped_missing_files"] = sum(
        1 for result in results if result["status"] == "skipped_missing"
    )
    summary["results"] = results
    logger.info(
        "Completed Binance raw sync run",
        uploaded_files=summary["uploaded_files"],
        skipped_existing_files=summary["skipped_existing_files"],
        skipped_missing_files=summary["skipped_missing_files"],
        total_files=len(results),
        destination_root=args.destination_root,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
