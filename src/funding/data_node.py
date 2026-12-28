"""Incremental Binance USD-M perpetual funding-rate ingestion."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import pandas as pd
from msm.settings import ASSET_IDENTIFIER_DIMENSION
from msm.time_index.assets import (
    AssetIndexedUpdaterConfiguration,
    AssetTimestampedUpdater,
)
from pydantic import field_validator

from src.http_utils import fetch_json
from src.settings import (
    BINANCE_FUTURES_TYPE,
    BINANCE_USDM_FUTURES_API_ROOT_URL,
    PERPETUAL_CONTRACT_TYPE,
)

from .storage import BinancePerpetualFundingRateStorage

UTC = dt.timezone.utc
FUNDING_HISTORY_PATH = "/fapi/v1/fundingRate"
FUNDING_HISTORY_LIMIT = 1000
FUNDING_OFFSET_START = dt.datetime(2019, 9, 1, tzinfo=UTC)


def _utc_timestamp(value: dt.datetime) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        return timestamp.tz_localize("UTC")
    return timestamp.tz_convert("UTC")


class BinancePerpetualFundingRateConfig(AssetIndexedUpdaterConfiguration):
    """Explicit registered USD-M perpetual scope for one shared funding table."""

    @field_validator("asset_list", mode="before")
    @classmethod
    def normalize_asset_scope(cls, value: Any) -> list[str]:
        if value is None:
            raise ValueError("Binance funding ingestion requires an explicit asset_list.")
        identifiers: list[str] = []
        for asset in value:
            if isinstance(asset, str):
                identifier = asset
            elif isinstance(asset, Mapping):
                identifier = asset.get("asset_identifier") or asset.get("unique_identifier")
            else:
                identifier = getattr(asset, "asset_identifier", None) or getattr(
                    asset, "unique_identifier", None
                )
            if not isinstance(identifier, str) or not identifier.strip():
                raise TypeError(
                    "Binance funding asset scopes require strings or Asset rows with a "
                    "non-empty asset_identifier/unique_identifier."
                )
            identifiers.append(identifier.strip())
        if not identifiers:
            raise ValueError("Binance funding ingestion requires at least one Future Asset.")
        return list(dict.fromkeys(identifiers))


@dataclass(frozen=True, slots=True)
class BinanceFundingAssetBinding:
    asset_identifier: str
    binance_symbol: str


def _latest_event(progress: Any) -> dt.datetime | None:
    """The latest time in one Asset's stored progress, which has one entry per event and revision."""

    if not isinstance(progress, Mapping):
        return progress
    times = [time for time in map(_latest_event, progress.values()) if time is not None]
    return max(times, default=None)


def funding_source_event_identifier(*, symbol: str, funding_time_ms: int, rate_type: str) -> str:
    """Return the stable identity of one Binance funding event."""

    return f"BINANCE_USDM_FUNDING:{symbol.upper()}:{int(funding_time_ms)}:{rate_type}"


def funding_source_revision(payload: Mapping[str, Any]) -> str:
    """Hash the economic fields supplied by Binance for deterministic replay."""

    canonical = {
        "fundingRate": str(payload.get("fundingRate", "")),
        "fundingTime": int(payload["fundingTime"]),
        "markPrice": str(payload.get("markPrice", "")),
        "rateType": str(payload.get("rateType") or "Regular"),
        "symbol": str(payload["symbol"]).upper(),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def normalize_funding_history_payload(
    payload: Any,
    *,
    asset_identifier: str,
    expected_symbol: str,
    start: dt.datetime,
    end: dt.datetime,
) -> pd.DataFrame:
    """Validate one provider response and return canonical storage rows."""

    if not isinstance(payload, list):
        raise ValueError("Binance funding history must return a JSON array.")
    start_time = _utc_timestamp(start)
    end_time = _utc_timestamp(end)
    rows: list[dict[str, Any]] = []
    for raw in payload:
        if not isinstance(raw, Mapping):
            raise ValueError("Binance funding history rows must be JSON objects.")
        symbol = str(raw.get("symbol") or "").upper()
        if symbol != expected_symbol.upper():
            raise ValueError(
                f"Binance funding history returned symbol {symbol!r}; "
                f"expected {expected_symbol.upper()!r}."
            )
        try:
            funding_time_ms = int(raw["fundingTime"])
            funding_rate = float(raw["fundingRate"])
            mark_price = float(raw["markPrice"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid Binance funding row for {symbol}.") from exc
        if not math.isfinite(funding_rate):
            raise ValueError(f"Binance funding rate for {symbol} must be finite.")
        if not math.isfinite(mark_price) or mark_price <= 0:
            raise ValueError(f"Binance funding mark price for {symbol} must be positive.")
        # Nanoseconds: the only unit MetaTables takes in a time index.
        time_index = pd.Timestamp(funding_time_ms, unit="ms", tz="UTC").as_unit("ns")
        if time_index < start_time or time_index > end_time:
            raise ValueError(
                f"Binance funding event for {symbol} falls outside the requested window."
            )
        rate_type = str(raw.get("rateType") or "Regular").strip()
        if not rate_type or len(rate_type) > 32:
            raise ValueError(f"Invalid Binance funding rateType for {symbol}.")
        source_event_identifier = funding_source_event_identifier(
            symbol=symbol,
            funding_time_ms=funding_time_ms,
            rate_type=rate_type,
        )
        rows.append(
            {
                "time_index": time_index,
                ASSET_IDENTIFIER_DIMENSION: asset_identifier,
                "source_event_identifier": source_event_identifier,
                "source_revision": funding_source_revision(raw),
                # The settled rate and mark become economically knowable at the
                # provider settlement timestamp, which is the as-known boundary.
                "observed_at": time_index,
                "funding_rate": funding_rate,
                "mark_price": mark_price,
                "rate_type": rate_type,
            }
        )
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame(rows)
    index_names = list(BinancePerpetualFundingRateStorage.__index_names__)
    if frame.duplicated(subset=index_names).any():
        raise ValueError(f"Binance funding history contains duplicate events for {symbol}.")
    return frame.set_index(index_names).sort_index()


def fetch_binance_usdm_funding_history(
    *,
    symbol: str,
    asset_identifier: str,
    start: dt.datetime,
    end: dt.datetime,
    fetcher: Callable[..., Any] = fetch_json,
) -> pd.DataFrame:
    """Fetch one inclusive window, following Binance's ascending pagination."""

    start_ms = int(pd.Timestamp(start).timestamp() * 1000)
    end_ms = int(pd.Timestamp(end).timestamp() * 1000)
    if end_ms < start_ms:
        return pd.DataFrame()
    frames: list[pd.DataFrame] = []
    cursor_ms = start_ms
    while cursor_ms <= end_ms:
        query = urlencode(
            {
                "symbol": symbol.upper(),
                "startTime": cursor_ms,
                "endTime": end_ms,
                "limit": FUNDING_HISTORY_LIMIT,
            }
        )
        payload = fetcher(
            f"{BINANCE_USDM_FUTURES_API_ROOT_URL}{FUNDING_HISTORY_PATH}?{query}",
            source_name=f"Binance USD-M funding history for {symbol.upper()}",
        )
        frame = normalize_funding_history_payload(
            payload,
            asset_identifier=asset_identifier,
            expected_symbol=symbol,
            start=dt.datetime.fromtimestamp(cursor_ms / 1000, tz=UTC),
            end=end,
        )
        if frame.empty:
            break
        frames.append(frame)
        last_time = frame.index.get_level_values("time_index").max()
        # The provider interval is inclusive. Repeat the last timestamp so a
        # page split between Regular/Special events cannot skip either row;
        # exact overlap is removed after all pages are combined.
        next_cursor_ms = int(last_time.timestamp() * 1000)
        if next_cursor_ms <= cursor_ms:
            if len(payload) >= FUNDING_HISTORY_LIMIT:
                raise RuntimeError(f"Binance funding pagination did not advance for {symbol}.")
            break
        cursor_ms = next_cursor_ms
        if len(payload) < FUNDING_HISTORY_LIMIT:
            break
    if not frames:
        return pd.DataFrame()
    result = pd.concat(frames).sort_index()
    result = result.loc[~result.index.duplicated(keep="last")]
    return result


class BinancePerpetualFundingRateDataNode(AssetTimestampedUpdater):
    """Publish Binance USD-M settled funding events to the shared storage table."""

    OFFSET_START = FUNDING_OFFSET_START

    def __init__(
        self,
        config: BinancePerpetualFundingRateConfig,
        *,
        hash_namespace: str | None = None,
    ) -> None:
        self.funding_config = config
        self._asset_bindings: dict[str, BinanceFundingAssetBinding] | None = None
        super().__init__(
            config=config,
            output_table=BinancePerpetualFundingRateStorage,
            hash_namespace=hash_namespace,
        )

    @classmethod
    def _required_output_table(cls) -> type[BinancePerpetualFundingRateStorage]:
        return BinancePerpetualFundingRateStorage

    def dependencies(self) -> dict:
        return {}

    def _resolve_asset_bindings(self) -> dict[str, BinanceFundingAssetBinding]:
        if self._asset_bindings is not None:
            return self._asset_bindings
        from src.assets.binance_asset_characteristics import (
            BINANCE_USDM_FUTURES_ASSET_FAMILY,
            load_binance_asset_characteristics_lookup,
        )

        identifiers = self.asset_unique_identifiers(self.funding_config.asset_list) or []
        lookup = load_binance_asset_characteristics_lookup(
            asset_unique_identifiers=identifiers
        ).by_asset_unique_identifier
        blockers: list[str] = []
        bindings: dict[str, BinanceFundingAssetBinding] = {}
        for identifier in identifiers:
            row = lookup.get(identifier)
            if row is None:
                blockers.append(f"missing Binance characteristics for {identifier}")
                continue
            if (
                row.asset_family != BINANCE_USDM_FUTURES_ASSET_FAMILY
                or row.asset_kind != "usdm_future"
                or row.futures_type != BINANCE_FUTURES_TYPE
                or row.contract_type != PERPETUAL_CONTRACT_TYPE
                or not row.binance_symbol
                or not row.margin_asset_unique_identifier
                or row.quote_asset_unique_identifier != row.margin_asset_unique_identifier
            ):
                blockers.append(f"incompatible USD-M perpetual Future {identifier}")
                continue
            bindings[identifier] = BinanceFundingAssetBinding(
                asset_identifier=identifier,
                binance_symbol=row.binance_symbol.upper(),
            )
        if blockers:
            raise ValueError("Funding-rate scope is blocked: " + "; ".join(blockers))
        self._asset_bindings = bindings
        return bindings

    def get_asset_list(self) -> list[str]:
        return list(self._resolve_asset_bindings())

    def update(self) -> pd.DataFrame:
        end = self.update_statistics.limit_update_time or dt.datetime.now(UTC)
        end = end.astimezone(UTC)
        frames: list[pd.DataFrame] = []
        for identifier, binding in self._resolve_asset_bindings().items():
            last_update = _latest_event(
                self.update_statistics.get_last_update_for_identity(identifier)
            )
            start = (
                self.get_offset_start()
                if last_update is None
                else last_update + dt.timedelta(milliseconds=1)
            )
            if start > end:
                continue
            frame = fetch_binance_usdm_funding_history(
                symbol=binding.binance_symbol,
                asset_identifier=identifier,
                start=start,
                end=end,
            )
            if not frame.empty:
                frames.append(frame)
        return pd.concat(frames).sort_index() if frames else pd.DataFrame()


def run_binance_perpetual_funding_rate_datanode(
    asset_identifiers: list[str], *, hash_namespace: str | None = None
):
    """Attach migrated tables and update funding for registered perpetuals."""

    from src.assets.msm_runtime import create_futures_markets_runtime

    create_futures_markets_runtime(models=[BinancePerpetualFundingRateStorage])
    return BinancePerpetualFundingRateDataNode(
        config=BinancePerpetualFundingRateConfig(asset_list=asset_identifiers),
        hash_namespace=hash_namespace,
    ).run()


__all__ = [
    "BinanceFundingAssetBinding",
    "BinancePerpetualFundingRateConfig",
    "BinancePerpetualFundingRateDataNode",
    "fetch_binance_usdm_funding_history",
    "funding_source_event_identifier",
    "funding_source_revision",
    "normalize_funding_history_payload",
    "run_binance_perpetual_funding_rate_datanode",
]
