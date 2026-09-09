from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..assets.binance_spot_scope import resolve_spot_assets_for_tickers
from ..settings import (
    BINANCE_FUTURES_MARKET_TYPE,
    BINANCE_FUTURES_VENUE,
)

SPOT_ASSET_CLASS = "spot"
USDM_FUTURE_ASSET_CLASS = "usdm-future"

REPO_ROOT = Path(__file__).resolve().parents[2]
EmitFn = Callable[[str], None]


@dataclass(frozen=True)
class OhlcBarsDatanodeRunRequest:
    frequency_id: str
    asset_category_unique_identifier: str | None = None
    tickers: tuple[str, ...] = ()
    asset_class: str | None = None
    force_update: bool = True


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


def validate_ohlc_bars_request(request: OhlcBarsDatanodeRunRequest) -> None:
    has_asset_category = request.asset_category_unique_identifier is not None
    has_tickers = bool(request.tickers)

    if has_asset_category == has_tickers:
        raise ValueError(
            "Select exactly one runtime scope: pass either --asset-category or at least one "
            "--ticker."
        )

    if has_asset_category and request.asset_class is not None:
        raise ValueError(
            "--asset-class is only valid together with --ticker resolution, not with "
            "--asset-category."
        )

    if has_tickers and request.asset_class not in {SPOT_ASSET_CLASS, USDM_FUTURE_ASSET_CLASS}:
        raise ValueError(
            "--asset-class is required with --ticker and must be one of "
            f"{SPOT_ASSET_CLASS!r} or {USDM_FUTURE_ASSET_CLASS!r}."
        )


def _load_ohlc_node_types() -> tuple[Any, Any]:
    _load_repo_env()
    from ..data_nodes import BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode

    return BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode


def _attach_ohlc_runtime(
    frequency_id: str,
    *,
    include_futures_scope: bool = False,
) -> None:
    """Attach the markets runtime for an OHLC bars run before the DataNode is constructed.

    Per ADR 0006, MetaTables are registered by the SDK migration engine, not at runtime. This only
    *attaches* already-migrated tables: the trade-time bar StorageTable for ``frequency_id`` plus the
    spot asset/category models the updater's scope resolution queries. The frequency must be one of
    the migrated, supported frequencies; unsupported frequencies are rejected up front. If the
    project MetaTables have not been migrated, the SDK raises ``CatalogBootstrapError``, which is
    re-surfaced here with migrate-first guidance.
    """

    _load_repo_env()
    from ..assets.msm_runtime import attach_bars_runtime
    from ..data_nodes.binance_bars_storage import (
        SUPPORTED_BAR_FREQUENCIES,
        is_supported_bar_frequency,
        trade_time_bars_storage,
    )

    if not is_supported_bar_frequency(frequency_id):
        raise ValueError(
            f"Unsupported bar frequency {frequency_id!r}. Supported frequencies are "
            f"{', '.join(SUPPORTED_BAR_FREQUENCIES)}. If a new frequency is added, "
            "generate a scoped migration only for that exact trade-time bars table "
            "before using it."
        )

    try:
        from msm.maintenance.catalog import CatalogBootstrapError
    except ImportError:  # pragma: no cover - older/newer SDK layout.
        CatalogBootstrapError = ()  # type: ignore[assignment]

    try:
        attach_bars_runtime(
            [trade_time_bars_storage(frequency_id)],
            include_futures_scope=include_futures_scope,
        )
    except CatalogBootstrapError as exc:  # type: ignore[misc]
        raise RuntimeError(
            "Binance bar MetaTables are not migrated for this data source. Run "
            "`mainsequence migrations upgrade --provider src.migrations:migration head` "
            "before running bars DataNodes. "
            f"Underlying error: {exc}"
        ) from exc


def _emit_json(emit: EmitFn, payload: dict[str, Any]) -> None:
    emit(json.dumps(payload, indent=2, sort_keys=True))


def _normalize_ticker_selector(ticker: str) -> str:
    return ticker.strip().upper()


def _resolve_usdm_futures_assets_for_tickers(
    tickers: tuple[str, ...],
) -> list[Any]:
    from ..assets.binance_asset_characteristics import (
        BINANCE_USDM_FUTURES_ASSET_FAMILY,
        load_binance_asset_characteristics_by_binance_symbol,
    )
    from ..assets.binance_futures_msm import (
        resolve_registered_futures_assets_by_unique_identifier,
    )

    normalized_symbols = [
        _normalize_ticker_selector(ticker).replace("/", "") for ticker in tickers
    ]
    characteristics_by_symbol = load_binance_asset_characteristics_by_binance_symbol(
        binance_symbols=normalized_symbols,
        asset_family=BINANCE_USDM_FUTURES_ASSET_FAMILY,
        asset_kind="usdm_future",
        venue=BINANCE_FUTURES_VENUE,
        market_type=BINANCE_FUTURES_MARKET_TYPE,
    )
    missing_symbols = [
        symbol for symbol in normalized_symbols if symbol not in characteristics_by_symbol
    ]
    if missing_symbols:
        raise ValueError(
            "No registered Binance usdm-future asset matched Binance symbols: "
            f"{missing_symbols!r}."
        )

    ordered_characteristics = [
        characteristics_by_symbol[symbol] for symbol in normalized_symbols
    ]
    assets_by_unique_identifier = resolve_registered_futures_assets_by_unique_identifier(
        [
            characteristics.asset_unique_identifier
            for characteristics in ordered_characteristics
        ]
    )
    assets: list[Any] = []
    for characteristics in ordered_characteristics:
        asset = assets_by_unique_identifier[characteristics.asset_unique_identifier]
        assets.append(asset)
    return assets


def _resolve_assets_for_tickers(
    *,
    tickers: tuple[str, ...],
    asset_class: str,
) -> list[Any]:
    if asset_class == SPOT_ASSET_CLASS:
        return resolve_spot_assets_for_tickers(tickers)

    if asset_class == USDM_FUTURE_ASSET_CLASS:
        return _resolve_usdm_futures_assets_for_tickers(tickers)

    raise ValueError(f"Unsupported OHLC ticker asset class: {asset_class!r}.")


def _build_assets_summary(assets: list[Any]) -> dict[str, Any]:
    def identifier(asset: Any) -> str:
        if isinstance(asset, str):
            return asset
        return str(
            getattr(asset, "asset_identifier", None)
            or getattr(asset, "unique_identifier")
        )

    return {
        "resolved_asset_unique_identifiers": [identifier(asset) for asset in assets],
        "resolved_asset_ids": {
            identifier(asset): getattr(asset, "id", None) for asset in assets
        },
        "resolved_asset_uids": {
            identifier(asset): str(getattr(asset, "uid", ""))
            if getattr(asset, "uid", None) is not None
            else None
            for asset in assets
        },
        "resolved_tickers": [
            identifier(asset).split("__", maxsplit=1)[0].replace("/", "")
            for asset in assets
        ],
    }


def _build_ohlc_node_from_asset_category(
    request: OhlcBarsDatanodeRunRequest,
) -> tuple[Any, dict[str, Any], list[Any]]:
    BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode = _load_ohlc_node_types()
    config = BinanceTradeTimeBarsConfig(
        frequency_id=request.frequency_id,
        asset_category_unique_identifier=request.asset_category_unique_identifier,
    )
    _attach_ohlc_runtime(request.frequency_id)
    node = BinanceTradeTimeBarsNode(config=config)
    assets = node.get_asset_list()
    summary = {
        "dataset": "ohlc",
        "frequency_id": request.frequency_id,
        "runtime_scope": "asset_category",
        "asset_category_unique_identifier": request.asset_category_unique_identifier,
        **_build_assets_summary(assets),
    }
    return node, summary, assets


def _build_ohlc_node_from_tickers(
    request: OhlcBarsDatanodeRunRequest,
) -> tuple[Any, dict[str, Any], list[Any]]:
    if request.asset_class is None:
        raise ValueError("Missing asset_class for ticker-based OHLC DataNode resolution.")

    _attach_ohlc_runtime(
        request.frequency_id,
        include_futures_scope=request.asset_class == USDM_FUTURE_ASSET_CLASS,
    )
    assets = _resolve_assets_for_tickers(
        tickers=request.tickers,
        asset_class=request.asset_class,
    )
    BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode = _load_ohlc_node_types()
    config = BinanceTradeTimeBarsConfig(
        frequency_id=request.frequency_id,
        asset_list=assets,
    )
    node = BinanceTradeTimeBarsNode(config=config)
    summary = {
        "dataset": "ohlc",
        "frequency_id": request.frequency_id,
        "runtime_scope": "ticker",
        "asset_class": request.asset_class,
        "requested_tickers": list(request.tickers),
        **_build_assets_summary(assets),
    }
    return node, summary, assets


def run_ohlc_bars_datanode(
    request: OhlcBarsDatanodeRunRequest,
    *,
    emit: EmitFn = print,
) -> None:
    validate_ohlc_bars_request(request)

    if request.asset_category_unique_identifier is not None:
        node, summary, assets = _build_ohlc_node_from_asset_category(request)
    else:
        node, summary, assets = _build_ohlc_node_from_tickers(request)

    emit("Planned Binance OHLC DataNode run")
    _emit_json(emit, summary)

    if not assets:
        emit("The selected runtime scope resolved no assets. Nothing to run.")
        return

    emit(f"DataNode identifier: {node.output_table.__metatable_identifier__}")
    emit(f"DataNode storage table: {node.output_table.__table__.fullname}")
    emit(f"DataNode update_hash: {node.update_hash}")
    emit("Running DataNode update...")
    result = node.run(debug_mode=True, force_update=request.force_update)
    emit(f"Run completed with result type: {type(result).__name__}")
    emit(str(result))


__all__ = [
    "OhlcBarsDatanodeRunRequest",
    "SPOT_ASSET_CLASS",
    "USDM_FUTURE_ASSET_CLASS",
    "run_ohlc_bars_datanode",
    "validate_ohlc_bars_request",
]
