from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..assets.binance_spot_scope import resolve_spot_assets_for_tickers
from ..settings import BINANCE_FUTURES_VENUE, BINANCE_VENUE, PERPETUAL_CONTRACT_TYPE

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


def _load_mainsequence_client() -> Any:
    _load_repo_env()
    import mainsequence.client as msc

    return msc


def _load_ohlc_node_types() -> tuple[Any, Any]:
    _load_repo_env()
    from ..data_nodes import BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode

    return BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode


def _attach_ohlc_runtime(frequency_id: str) -> None:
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
            f"{', '.join(SUPPORTED_BAR_FREQUENCIES)}. Add the frequency to "
            "SUPPORTED_BAR_FREQUENCIES and run `mainsequence migrations upgrade --to head` "
            "before using a new frequency."
        )

    try:
        from msm.maintenance.catalog import CatalogBootstrapError
    except ImportError:  # pragma: no cover - older/newer SDK layout.
        CatalogBootstrapError = ()  # type: ignore[assignment]

    try:
        attach_bars_runtime([trade_time_bars_storage(frequency_id)])
    except CatalogBootstrapError as exc:  # type: ignore[misc]
        raise RuntimeError(
            "Binance bar MetaTables are not migrated for this data source. Run "
            "`mainsequence migrations upgrade --to head` (provider "
            "mainsequence_migrations:migration) before running bars DataNodes. "
            f"Underlying error: {exc}"
        ) from exc


def _emit_json(emit: EmitFn, payload: dict[str, Any]) -> None:
    emit(json.dumps(payload, indent=2, sort_keys=True))


def _normalize_ticker_selector(ticker: str) -> str:
    return ticker.strip().upper()


def _matches_supported_asset_class(asset: Any, asset_class: str) -> bool:
    snapshot = getattr(asset, "current_snapshot", None)
    venue_specific_properties = getattr(snapshot, "venue_specific_properties", None) or {}
    venue = str(venue_specific_properties.get("venue") or "")
    asset_kind = str(venue_specific_properties.get("asset_kind") or "")
    contract_type = str(venue_specific_properties.get("contract_type") or "")

    if asset_class == SPOT_ASSET_CLASS:
        return venue == BINANCE_VENUE and asset_kind == "spot"

    if asset_class == USDM_FUTURE_ASSET_CLASS:
        return (
            venue == BINANCE_FUTURES_VENUE
            and asset_kind == "usdm_future"
            and contract_type == PERPETUAL_CONTRACT_TYPE
        )

    return False


def _resolve_assets_for_tickers(
    *,
    tickers: tuple[str, ...],
    asset_class: str,
) -> list[Any]:
    if asset_class == SPOT_ASSET_CLASS:
        return resolve_spot_assets_for_tickers(tickers)

    msc = _load_mainsequence_client()
    resolved_assets: list[Any] = []

    for ticker in tickers:
        normalized_ticker = _normalize_ticker_selector(ticker)
        candidates = msc.Asset.filter(ticker=normalized_ticker)
        matching_assets = [
            asset
            for asset in candidates
            if _matches_supported_asset_class(asset, asset_class)
        ]

        if not matching_assets:
            raise ValueError(
                f"No registered Binance {asset_class} asset matched ticker {normalized_ticker!r}."
            )

        if len(matching_assets) > 1:
            raise ValueError(
                f"Ticker {normalized_ticker!r} matched multiple Binance {asset_class} assets: "
                f"{[asset.unique_identifier for asset in matching_assets]!r}."
            )

        resolved_assets.append(matching_assets[0])

    return resolved_assets


def _build_assets_summary(assets: list[Any]) -> dict[str, Any]:
    return {
        "resolved_asset_unique_identifiers": [asset.unique_identifier for asset in assets],
        "resolved_asset_ids": {
            asset.unique_identifier: getattr(asset, "id", None) for asset in assets
        },
        "resolved_asset_uids": {
            asset.unique_identifier: str(getattr(asset, "uid", ""))
            if getattr(asset, "uid", None) is not None
            else None
            for asset in assets
        },
        "resolved_tickers": [
            getattr(getattr(asset, "current_snapshot", None), "ticker", None) for asset in assets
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

    assets = _resolve_assets_for_tickers(
        tickers=request.tickers,
        asset_class=request.asset_class,
    )
    BinanceTradeTimeBarsConfig, BinanceTradeTimeBarsNode = _load_ohlc_node_types()
    config = BinanceTradeTimeBarsConfig(
        frequency_id=request.frequency_id,
        asset_list=assets,
    )
    _attach_ohlc_runtime(request.frequency_id)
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

    emit(f"DataNode identifier: {node.storage_table.__markets_base_identifier__}")
    emit(f"DataNode storage_hash: {node.storage_hash}")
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
