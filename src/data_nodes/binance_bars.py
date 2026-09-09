from __future__ import annotations

"""Binance DataNode definitions for kline, trade-time, and trade-imbalance bars."""

import datetime as dt
import gc
import os
import subprocess
import uuid
from collections import OrderedDict, deque
from collections.abc import Mapping
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

import pandas as pd
from msm.data_nodes import (
    AssetIndexedDataNode,
    AssetIndexedDataNodeConfiguration,
)
from msm.data_nodes.assets import MarketAssetScopeItem
from pydantic import Field, field_validator

from ..assets.binance_asset_characteristics import (
    BinanceAssetCharacteristics,
    load_binance_asset_characteristics_lookup,
    load_binance_spot_asset_characteristics_lookup,
    resolve_binance_spot_asset_characteristics_by_identity,
)
from ..assets.binance_spot_scope import (
    looks_like_binance_spot_category_unique_identifier,
    resolve_spot_assets_from_category_unique_identifier,
)
from ..binance_raw_locations import (
    SPOT_SOURCE_KIND,
    USDM_PERPETUAL_SOURCE_KIND,
    kline_processing_chunks,
    kline_relative_location,
    normalize_frequency_id,
    parse_frequency_seconds,
    trade_processing_chunks,
    trade_relative_location,
)
from ..binance_raw_storage import MissingRawFile, materialize_raw_zip_file
from ..settings import (
    BINANCE_BARS_HARD_RSS_MB_ENV,
    BINANCE_BARS_MAX_MEMORY_MB_ENV,
    BINANCE_BARS_MAX_PENDING_FRAMES_ENV,
    BINANCE_BARS_MAX_WORKERS_ENV,
    BINANCE_BARS_SOFT_RSS_MB_ENV,
    BINANCE_FUTURES_VENUE,
    BINANCE_SPOT_API_ROOT_URL,
    BINANCE_TRADES_BATCH_UPDATE_DAYS_ENV,
    BINANCE_TRADES_READ_CHUNK_ROWS_ENV,
    BINANCE_USDM_FUTURES_API_ROOT_URL,
    BINANCE_VENUE,
    PERPETUAL_CONTRACT_TYPE,
)
from .binance_bars_storage import (
    BinanceTradeImbalanceBarsStorage,
    kline_bars_storage,
    trade_time_bars_storage,
)
from .binance_bars_support import (
    DEFAULT_TRADE_BATCH_UPDATE_DAYS,
    KLINE_BATCH_UPDATE_DAYS,
    LAST_AVAILABLE_DAYS,
    BinanceAssetBinding,
    _accumulate_time_bar_rows_from_zip,
    _build_information_bars_from_zip,
    _build_kline_frame_from_zip,
    _build_time_bar_frame_from_agg,
    _env_int,
    _filter_frame_to_requested_range,
    _InformationBarState,
    _range_window,
    _request_json_payload,
    _spot_status_map,
    _usdm_perpetual_status_map,
)

UTC = dt.timezone.utc
MS_MARKETS_SPOT_ASSET_TYPE = "currency_spot"


def _coerce_uuid(value: uuid.UUID | str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


class BinanceBarsBaseConfig(AssetIndexedDataNodeConfiguration):
    asset_category_unique_identifier: str | None = Field(
        default=None,
        description="Optional AssetCategory unique_identifier used to resolve the updater universe.",
    )

    @field_validator("asset_list", mode="before")
    @classmethod
    def normalize_asset_scope(cls, value):
        """Normalize SDK/API Asset rows to the SDK-8 asset scope contract."""

        if value is None:
            return None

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
                    "Binance bar asset scopes require strings or Asset rows with a "
                    "non-empty asset_identifier/unique_identifier."
                )
            identifiers.append(identifier.strip())
        return identifiers


class BinanceKlineBarsConfig(BinanceBarsBaseConfig):
    frequency_id: str = Field(
        ...,
        description="Binance kline interval, for example 1m, 5m, 1h, or 1d.",
    )


class BinanceTradeTimeBarsConfig(BinanceBarsBaseConfig):
    frequency_id: str = Field(
        ...,
        description="Target trade-derived time-bar interval, for example 1m, 5m, 1h, or 1d.",
    )


class BinanceTradeImbalanceBarsConfig(BinanceBarsBaseConfig):
    ema_alpha: float = Field(
        default=0.001,
        gt=0,
        lt=1,
        description="EMA smoothing factor used to update the imbalance threshold.",
    )
    warmup_bars: int = Field(
        default=20,
        ge=1,
        description="Number of initial bars built before the dynamic imbalance threshold is active.",
    )
    warmup_lookahead_trades: int = Field(
        default=50_000,
        ge=1,
        description="Number of trades used to estimate the initial expected volume per bar.",
    )


class BaseBinanceBarsNode(AssetIndexedDataNode):
    OFFSET_START = dt.datetime(2018, 1, 1, tzinfo=UTC)
    BATCH_UPDATE_DAYS = 30
    LAST_AVAILABLE_DAYS = LAST_AVAILABLE_DAYS

    def __init__(self, config: BinanceBarsBaseConfig, *args, **kwargs):
        self.binance_bars_config = config
        self._asset_bindings: dict[str, BinanceAssetBinding] | None = None
        self._spot_characteristics_by_unique_identifier: (
            dict[str, BinanceAssetCharacteristics] | None
        ) = None
        self._characteristics_by_unique_identifier: (
            dict[str, BinanceAssetCharacteristics] | None
        ) = None
        super().__init__(config=config, *args, **kwargs)

    def dependencies(self) -> dict:
        return {}

    def get_asset_list(self) -> list[MarketAssetScopeItem]:
        assets = [binding.asset for binding in self._resolve_asset_bindings().values()]
        return self.validate_asset_list(assets) or []

    def _resolve_asset_bindings(self) -> dict[str, BinanceAssetBinding]:
        if self._asset_bindings is not None:
            return self._asset_bindings

        config = self.binance_bars_config
        assets: list[MarketAssetScopeItem]
        if config.asset_list:
            assets = self.validate_asset_list(config.asset_list) or []
        elif config.asset_category_unique_identifier:
            assets = self._load_assets_from_category_unique_identifier(
                config.asset_category_unique_identifier
            )
        else:
            raise ValueError(
                f"{self.__class__.__name__} requires either config.asset_list or "
                "config.asset_category_unique_identifier."
            )

        self._characteristics_by_unique_identifier = (
            self._load_characteristics_by_asset_identity(assets)
        )

        bindings = {
            self._asset_unique_identifier(asset): self._build_asset_binding(asset)
            for asset in assets
        }
        self._asset_bindings = bindings
        return bindings

    def _is_migrated_spot_asset(self, asset: MarketAssetScopeItem) -> bool:
        asset_type = (
            str(asset.get("asset_type") or "")
            if isinstance(asset, Mapping)
            else str(getattr(asset, "asset_type", "") or "")
        )
        unique_identifier = self._asset_unique_identifier(asset)
        return asset_type == MS_MARKETS_SPOT_ASSET_TYPE or (
            "/" in unique_identifier and unique_identifier.endswith("__BINANCE")
        )

    def _load_characteristics_by_asset_identity(
        self,
        assets: list[MarketAssetScopeItem],
    ) -> dict[str, BinanceAssetCharacteristics]:
        if not assets:
            return {}

        unique_identifiers = [self._asset_unique_identifier(asset) for asset in assets]
        lookup = load_binance_asset_characteristics_lookup(
            asset_unique_identifiers=unique_identifiers,
        )
        return lookup.by_asset_unique_identifier

    @staticmethod
    def _asset_uid(
        asset: MarketAssetScopeItem,
    ) -> uuid.UUID | None:
        if isinstance(asset, str):
            return None
        if isinstance(asset, Mapping):
            raw_uid = asset.get("uid")
        else:
            raw_uid = getattr(asset, "uid", None)
        if raw_uid is None:
            return None
        if isinstance(raw_uid, uuid.UUID):
            return raw_uid
        return uuid.UUID(str(raw_uid))

    def _load_spot_characteristics_by_asset_identity(
        self,
        assets: list[MarketAssetScopeItem],
    ) -> dict[str, BinanceAssetCharacteristics]:
        if not assets:
            return {}

        asset_uids = [
            asset_uid
            for asset_uid in (self._asset_uid(asset) for asset in assets)
            if asset_uid is not None
        ]
        unique_identifiers = [self._asset_unique_identifier(asset) for asset in assets]
        lookup = load_binance_spot_asset_characteristics_lookup(
            asset_uids=asset_uids,
            asset_unique_identifiers=unique_identifiers,
        )
        return {
            unique_identifier: resolve_binance_spot_asset_characteristics_by_identity(
                asset_uid=self._asset_uid(asset),
                asset_unique_identifier=unique_identifier,
                lookup=lookup,
            )
            for asset, unique_identifier in zip(
                assets, unique_identifiers, strict=False
            )
        }

    def _get_spot_characteristics(
        self,
        unique_identifier: str,
        *,
        asset_uid: uuid.UUID | None = None,
    ) -> BinanceAssetCharacteristics:
        cached = self._spot_characteristics_by_unique_identifier or {}
        if unique_identifier not in cached:
            lookup = load_binance_spot_asset_characteristics_lookup(
                asset_uids=[asset_uid] if asset_uid is not None else None,
                asset_unique_identifiers=[unique_identifier],
            )
            resolved = resolve_binance_spot_asset_characteristics_by_identity(
                asset_uid=asset_uid,
                asset_unique_identifier=unique_identifier,
                lookup=lookup,
            )
            cached = {**cached, unique_identifier: resolved}
            self._spot_characteristics_by_unique_identifier = cached
        return cached[unique_identifier]

    def _get_binance_characteristics(
        self,
        unique_identifier: str,
    ) -> BinanceAssetCharacteristics | None:
        cached = getattr(self, "_characteristics_by_unique_identifier", None)
        if cached is None:
            lookup = load_binance_asset_characteristics_lookup(
                asset_unique_identifiers=[unique_identifier],
            )
            cached = lookup.by_asset_unique_identifier
            self._characteristics_by_unique_identifier = cached
        return cached.get(unique_identifier)

    def _load_assets_from_category_unique_identifier(
        self,
        asset_category_unique_identifier: str,
    ) -> list[MarketAssetScopeItem]:
        if looks_like_binance_spot_category_unique_identifier(
            asset_category_unique_identifier
        ):
            spot_assets = resolve_spot_assets_from_category_unique_identifier(
                asset_category_unique_identifier,
            )
            spot_identifiers = [str(asset.unique_identifier) for asset in spot_assets]
            return self.validate_asset_list(spot_identifiers, allow_empty=True) or []

        from msm.api.assets import Asset, AssetCategory, AssetCategoryMembership
        from msm.api.base import operation_result_rows
        from msm.repositories.crud import search_model

        asset_category = AssetCategory.get_by_unique_identifier(
            asset_category_unique_identifier
        )
        if asset_category is None:
            raise ValueError(
                "Missing ms-markets Binance asset category for DataNode config: "
                f"{asset_category_unique_identifier!r}"
            )

        memberships = AssetCategoryMembership.filter(
            category_uid=asset_category.uid,
            limit=10_000,
        )
        asset_uids = [membership.asset_uid for membership in memberships]
        if not asset_uids:
            return []

        normalized_asset_uids = sorted({_coerce_uuid(asset_uid) for asset_uid in asset_uids}, key=str)
        result = search_model(
            Asset._active_context(),
            model=Asset.__table__,
            in_filters={"uid": normalized_asset_uids},
            limit=max(500, len(normalized_asset_uids)),
        )
        assets_by_uid = {
            _coerce_uuid(asset.uid): asset
            for asset in (
                Asset.model_validate(row) for row in operation_result_rows(result)
            )
        }
        missing = [
            str(asset_uid)
            for asset_uid in asset_uids
            if _coerce_uuid(asset_uid) not in assets_by_uid
        ]
        if missing:
            raise ValueError(
                "Binance asset category contains asset UUIDs that could not be loaded "
                "from ms-markets AssetTable: "
                f"{missing!r}"
            )
        asset_identifiers = [
            str(assets_by_uid[_coerce_uuid(asset_uid)].unique_identifier)
            for asset_uid in asset_uids
        ]
        return self.validate_asset_list(asset_identifiers, allow_empty=True) or []

    def _build_asset_binding(self, asset: MarketAssetScopeItem) -> BinanceAssetBinding:
        unique_identifier = self._asset_unique_identifier(asset)
        characteristics = self._get_binance_characteristics(unique_identifier)
        if characteristics is not None:
            return self._build_asset_binding_from_characteristics(
                asset,
                unique_identifier,
                characteristics,
            )

        if self._is_migrated_spot_asset(asset):
            return self._build_ms_markets_spot_asset_binding(asset)

        snapshot = asset.current_snapshot
        if snapshot is None:
            raise ValueError(
                f"Asset {asset.unique_identifier!r} is missing current_snapshot metadata."
            )

        venue_specific_properties = snapshot.venue_specific_properties or {}
        venue = str(venue_specific_properties.get("venue") or "")
        market_type = str(venue_specific_properties.get("market_type") or "")
        asset_kind = str(venue_specific_properties.get("asset_kind") or "")
        binance_symbol = str(venue_specific_properties.get("binance_symbol") or "")

        if venue == BINANCE_VENUE and asset_kind == "spot":
            if not binance_symbol:
                raise ValueError(
                    f"Spot asset {asset.unique_identifier!r} is missing binance_symbol metadata."
                )
            return BinanceAssetBinding(
                asset=asset,
                unique_identifier=asset.unique_identifier,
                binance_symbol=binance_symbol.upper(),
                source_kind=SPOT_SOURCE_KIND,
                venue=venue,
                market_type=market_type,
                asset_kind=asset_kind,
            )

        if venue == BINANCE_FUTURES_VENUE and asset_kind == "usdm_future":
            contract_type = str(venue_specific_properties.get("contract_type") or "")
            if contract_type != PERPETUAL_CONTRACT_TYPE:
                raise ValueError(
                    f"USDM futures bars only support perpetual contracts; got {contract_type!r} "
                    f"for {asset.unique_identifier!r}."
                )
            if not binance_symbol:
                raise ValueError(
                    f"USDM perpetual asset {asset.unique_identifier!r} is missing binance_symbol metadata."
                )
            return BinanceAssetBinding(
                asset=asset,
                unique_identifier=asset.unique_identifier,
                binance_symbol=binance_symbol.upper(),
                source_kind=USDM_PERPETUAL_SOURCE_KIND,
                venue=venue,
                market_type=market_type,
                asset_kind=asset_kind,
            )

        raise ValueError(
            f"Unsupported Binance bars asset {asset.unique_identifier!r}. "
            "Only Binance spot pairs and Binance USD-M perpetuals are currently supported."
        )

    def _build_asset_binding_from_characteristics(
        self,
        asset: MarketAssetScopeItem,
        unique_identifier: str,
        characteristics: BinanceAssetCharacteristics,
    ) -> BinanceAssetBinding:
        binance_symbol = str(characteristics.binance_symbol or "").upper()
        if characteristics.venue == BINANCE_VENUE and characteristics.asset_kind == "spot":
            if not binance_symbol:
                raise ValueError(
                    "Migrated Binance spot asset is missing binance_symbol in "
                    f"BinanceAssetCharacteristics: {unique_identifier!r}."
                )
            return BinanceAssetBinding(
                asset=asset,
                unique_identifier=unique_identifier,
                binance_symbol=binance_symbol,
                source_kind=SPOT_SOURCE_KIND,
                venue=characteristics.venue,
                market_type=characteristics.market_type,
                asset_kind=characteristics.asset_kind,
            )

        if (
            characteristics.venue == BINANCE_FUTURES_VENUE
            and characteristics.asset_kind == "usdm_future"
        ):
            if characteristics.contract_type != PERPETUAL_CONTRACT_TYPE:
                raise ValueError(
                    "USDM futures bars only support perpetual contracts; got "
                    f"{characteristics.contract_type!r} for {unique_identifier!r}."
                )
            if not binance_symbol:
                raise ValueError(
                    "Migrated USDM perpetual asset is missing binance_symbol in "
                    f"BinanceAssetCharacteristics: {unique_identifier!r}."
                )
            return BinanceAssetBinding(
                asset=asset,
                unique_identifier=unique_identifier,
                binance_symbol=binance_symbol,
                source_kind=USDM_PERPETUAL_SOURCE_KIND,
                venue=characteristics.venue,
                market_type=characteristics.market_type,
                asset_kind=characteristics.asset_kind,
            )

        raise ValueError(
            f"Unsupported Binance bars asset {unique_identifier!r} from "
            "BinanceAssetCharacteristics. Only Binance spot pairs and Binance USD-M "
            "perpetuals are currently supported."
        )

    def _build_ms_markets_spot_asset_binding(
        self,
        asset: MarketAssetScopeItem,
    ) -> BinanceAssetBinding:
        unique_identifier = self._asset_unique_identifier(asset)
        characteristics = self._get_spot_characteristics(
            unique_identifier,
            asset_uid=self._asset_uid(asset),
        )
        binance_symbol = str(characteristics.binance_symbol or "").upper()
        if not binance_symbol:
            raise ValueError(
                "Migrated Binance spot asset is missing binance_symbol in "
                f"BinanceAssetCharacteristics: {unique_identifier!r}."
            )
        return BinanceAssetBinding(
            asset=asset,
            unique_identifier=unique_identifier,
            binance_symbol=binance_symbol,
            source_kind=SPOT_SOURCE_KIND,
            venue=characteristics.venue,
            market_type=characteristics.market_type,
            asset_kind=characteristics.asset_kind,
        )

    def _status_maps_by_source(self) -> dict[str, dict[str, str]]:
        return {
            SPOT_SOURCE_KIND: _spot_status_map(),
            USDM_PERPETUAL_SOURCE_KIND: _usdm_perpetual_status_map(),
        }

    def _fetch_first_available_trading_date(
        self, binding: BinanceAssetBinding
    ) -> dt.date | None:
        if binding.source_kind == SPOT_SOURCE_KIND:
            url = (
                f"{BINANCE_SPOT_API_ROOT_URL}/api/v3/klines?symbol={binding.binance_symbol}"
                "&interval=1d&limit=1&startTime=0"
            )
            source_name = (
                f"Binance spot first-trade discovery for {binding.binance_symbol}"
            )
        else:
            url = (
                f"{BINANCE_USDM_FUTURES_API_ROOT_URL}/fapi/v1/klines?symbol={binding.binance_symbol}"
                "&interval=1d&limit=1&startTime=0"
            )
            source_name = (
                f"Binance USDM first-trade discovery for {binding.binance_symbol}"
            )

        payload = _request_json_payload(
            url, timeout_seconds=10, source_name=source_name
        )
        if not payload:
            return None
        first_trade_ms = int(payload[0][0])
        return dt.datetime.fromtimestamp(first_trade_ms / 1000, tz=UTC).date()

    def _last_update_for_asset(self, unique_identifier: str) -> dt.datetime:
        """Return the last persisted ``time_index`` for an asset, or the node offset start.

        The ms-markets ``UpdateStatistics.get_last_update_for_identity`` returns ``None`` for an
        asset that has never been updated, so first-run assets fall back to ``get_offset_start()``.
        """

        last_update = self.update_statistics.get_last_update_for_identity(
            unique_identifier
        )
        if last_update is None:
            return self.get_offset_start()
        return last_update

    def _get_active_assets_and_start_dates(self) -> dict[str, dt.date]:
        bindings = self._resolve_asset_bindings()
        status_maps = self._status_maps_by_source()
        start_date_map: dict[str, dt.date] = {}

        for unique_identifier, binding in bindings.items():
            source_status_map = status_maps[binding.source_kind]
            if source_status_map.get(binding.binance_symbol) != "TRADING":
                self.logger.debug(
                    "Skipping %s (%s) because Binance status is not TRADING.",
                    unique_identifier,
                    binding.binance_symbol,
                )
                continue

            last_update = self._last_update_for_asset(unique_identifier)
            if last_update > self.OFFSET_START:
                start_date_map[unique_identifier] = last_update.date()
                continue

            first_available_date = self._fetch_first_available_trading_date(binding)
            if first_available_date is None:
                self.logger.warning(
                    "Could not discover first Binance trading date for %s (%s).",
                    unique_identifier,
                    binding.binance_symbol,
                )
                continue
            start_date_map[unique_identifier] = first_available_date

        return start_date_map

    def _batch_update_days(self) -> int:
        return self.BATCH_UPDATE_DAYS

    def _calculate_update_ranges(
        self, start_date_map: dict[str, dt.date]
    ) -> dict[str, pd.DatetimeIndex]:
        update_ranges: dict[str, pd.DatetimeIndex] = {}
        last_available_date = (
            dt.datetime.now(UTC) - dt.timedelta(days=self.LAST_AVAILABLE_DAYS)
        ).date()
        if self.update_statistics.limit_update_time is not None:
            last_available_date = min(
                last_available_date, self.update_statistics.limit_update_time.date()
            )

        for unique_identifier, historical_start in start_date_map.items():
            last_update = self._last_update_for_asset(unique_identifier).date()
            start_date = max(historical_start, last_update)
            end_date = min(
                start_date + dt.timedelta(days=self._batch_update_days()),
                last_available_date,
            )
            if end_date <= start_date:
                continue
            update_ranges[unique_identifier] = pd.date_range(
                start=start_date, end=end_date, freq="D", tz=UTC
            )

        return update_ranges

    def _log_asset_update_start(
        self,
        unique_identifier: str,
        date_range: pd.DatetimeIndex,
    ) -> None:
        self.logger.info(
            "Starting %s asset update for %s: %s -> %s (%d daily checkpoints).",
            self.__class__.__name__,
            unique_identifier,
            date_range[0].date(),
            date_range[-1].date(),
            len(date_range),
        )

    def _log_asset_update_finish(
        self,
        unique_identifier: str,
        frame: pd.DataFrame,
    ) -> None:
        self.logger.info(
            "Finished %s asset update for %s: %d rows produced.",
            self.__class__.__name__,
            unique_identifier,
            len(frame),
        )

    def _max_workers(self) -> int:
        return max(1, _env_int(BINANCE_BARS_MAX_WORKERS_ENV, 1))

    def _max_pending_frames(self) -> int:
        return max(1, _env_int(BINANCE_BARS_MAX_PENDING_FRAMES_ENV, 8))

    def _memory_budget_bytes(self) -> int | None:
        raw_value = os.environ.get(BINANCE_BARS_MAX_MEMORY_MB_ENV)
        if raw_value is None or raw_value.strip() == "":
            return None
        return int(raw_value) * 1024 * 1024

    def _soft_rss_budget_bytes(self) -> int | None:
        raw_value = os.environ.get(BINANCE_BARS_SOFT_RSS_MB_ENV)
        if raw_value is None or raw_value.strip() == "":
            return None
        return int(raw_value) * 1024 * 1024

    def _hard_rss_budget_bytes(self) -> int | None:
        raw_value = os.environ.get(BINANCE_BARS_HARD_RSS_MB_ENV)
        if raw_value is None or raw_value.strip() == "":
            return None
        return int(raw_value) * 1024 * 1024

    @staticmethod
    def _process_rss_bytes() -> int | None:
        # Use a process-level RSS reading only at asset and zip boundaries. The
        # node never probes memory inside the inner CSV chunk loop.
        try:
            result = subprocess.run(
                ["ps", "-o", "rss=", "-p", str(os.getpid())],
                check=True,
                capture_output=True,
                text=True,
            )
        except Exception:
            return None

        raw_value = result.stdout.strip()
        if raw_value == "":
            return None
        return int(raw_value) * 1024

    @staticmethod
    def _frame_memory_bytes(frame: pd.DataFrame) -> int:
        return int(frame.memory_usage(index=True, deep=True).sum())

    def _pending_frames_memory_bytes(
        self,
        pending_frames_by_asset: OrderedDict[str, pd.DataFrame],
    ) -> int:
        return sum(
            self._frame_memory_bytes(frame)
            for frame in pending_frames_by_asset.values()
            if not frame.empty
        )

    def _merge_output_frames(
        self,
        merged_output: pd.DataFrame | None,
        pending_frames_by_asset: OrderedDict[str, pd.DataFrame],
    ) -> pd.DataFrame | None:
        valid_frames: list[pd.DataFrame] = []
        if merged_output is not None and not merged_output.empty:
            valid_frames.append(merged_output)
        valid_frames.extend(
            frame for frame in pending_frames_by_asset.values() if not frame.empty
        )
        if not valid_frames:
            pending_frames_by_asset.clear()
            return None
        if len(valid_frames) == 1:
            pending_frames_by_asset.clear()
            return valid_frames[0]

        merged = pd.concat(valid_frames, axis=0)
        merged = merged[~merged.index.duplicated(keep="first")].sort_index()
        pending_frames_by_asset.clear()
        gc.collect()
        return merged

    def _total_output_memory_bytes(
        self,
        merged_output: pd.DataFrame | None,
        pending_frames_by_asset: OrderedDict[str, pd.DataFrame],
    ) -> int:
        total = 0
        if merged_output is not None and not merged_output.empty:
            total += self._frame_memory_bytes(merged_output)
        total += self._pending_frames_memory_bytes(pending_frames_by_asset)
        return total

    def _maybe_compact_pending_frames(
        self,
        merged_output: pd.DataFrame | None,
        pending_frames_by_asset: OrderedDict[str, pd.DataFrame],
        *,
        force: bool = False,
    ) -> pd.DataFrame | None:
        if not pending_frames_by_asset:
            return merged_output

        budget_bytes = self._memory_budget_bytes()
        should_compact = (
            force or len(pending_frames_by_asset) >= self._max_pending_frames()
        )
        if (
            budget_bytes is not None
            and self._total_output_memory_bytes(merged_output, pending_frames_by_asset)
            >= budget_bytes
        ):
            should_compact = True

        if not should_compact:
            return merged_output

        merged_output = self._merge_output_frames(
            merged_output, pending_frames_by_asset
        )
        if (
            budget_bytes is not None
            and merged_output is not None
            and not merged_output.empty
        ):
            merged_bytes = self._frame_memory_bytes(merged_output)
            if merged_bytes >= budget_bytes:
                raise RuntimeError(
                    f"{self.__class__.__name__} accumulated approximately {merged_bytes / (1024 * 1024):.1f} MB "
                    f"of output rows, which exceeds the configured {BINANCE_BARS_MAX_MEMORY_MB_ENV} budget. "
                    "Reduce the asset scope, update window, or trade chunk size."
                )
        return merged_output

    @staticmethod
    def _format_memory_mb(raw_bytes: int | None) -> str:
        if raw_bytes is None:
            return "unknown"
        return f"{raw_bytes / (1024 * 1024):.1f}"

    def _ensure_hard_rss_not_exceeded(self, *, context: str) -> int | None:
        rss_bytes = self._process_rss_bytes()
        hard_budget_bytes = self._hard_rss_budget_bytes()
        if rss_bytes is None or hard_budget_bytes is None:
            return rss_bytes
        if rss_bytes >= hard_budget_bytes:
            raise RuntimeError(
                f"{self.__class__.__name__} reached process RSS {self._format_memory_mb(rss_bytes)} MB after {context}, "
                f"which exceeds {BINANCE_BARS_HARD_RSS_MB_ENV}={self._format_memory_mb(hard_budget_bytes)} MB. "
                "The node stops here to avoid an out-of-memory failure."
            )
        return rss_bytes

    def _should_stop_for_soft_rss(
        self,
        *,
        context: str,
        processed_assets: int,
        remaining_assets: int,
        merged_output: pd.DataFrame | None,
        pending_frames_by_asset: OrderedDict[str, pd.DataFrame],
    ) -> tuple[pd.DataFrame | None, bool]:
        merged_output = self._maybe_compact_pending_frames(
            merged_output,
            pending_frames_by_asset,
        )
        rss_bytes = self._ensure_hard_rss_not_exceeded(context=context)
        soft_budget_bytes = self._soft_rss_budget_bytes()
        if (
            rss_bytes is None
            or soft_budget_bytes is None
            or rss_bytes < soft_budget_bytes
        ):
            return merged_output, False

        merged_output = self._maybe_compact_pending_frames(
            merged_output,
            pending_frames_by_asset,
            force=True,
        )
        rss_bytes = self._ensure_hard_rss_not_exceeded(context=context)
        if rss_bytes is None or rss_bytes < soft_budget_bytes:
            return merged_output, False

        if (
            processed_assets == 0
            and merged_output is None
            and not pending_frames_by_asset
        ):
            raise RuntimeError(
                f"{self.__class__.__name__} is already at process RSS {self._format_memory_mb(rss_bytes)} MB before "
                f"any asset output is available, exceeding {BINANCE_BARS_SOFT_RSS_MB_ENV}="
                f"{self._format_memory_mb(soft_budget_bytes)} MB."
            )

        self.logger.warning(
            "Stopping new Binance asset scheduling after %s because process RSS is %s MB, above %s=%s MB. "
            "%d assets are complete and %d remain queued. The current run will return only the completed assets.",
            context,
            self._format_memory_mb(rss_bytes),
            BINANCE_BARS_SOFT_RSS_MB_ENV,
            self._format_memory_mb(soft_budget_bytes),
            processed_assets,
            remaining_assets,
        )
        return merged_output, True

    def _should_stop_current_asset_after_zip(
        self,
        *,
        unique_identifier: str,
        location: str,
    ) -> bool:
        rss_bytes = self._ensure_hard_rss_not_exceeded(
            context=f"completing raw zip {location} for {unique_identifier}"
        )
        soft_budget_bytes = self._soft_rss_budget_bytes()
        if (
            rss_bytes is None
            or soft_budget_bytes is None
            or rss_bytes < soft_budget_bytes
        ):
            return False

        self.logger.warning(
            "Stopping asset %s after completing raw zip %s because process RSS is %s MB, above %s=%s MB. "
            "The started zip was read fully; later zips for this asset are deferred to a later run.",
            unique_identifier,
            location,
            self._format_memory_mb(rss_bytes),
            BINANCE_BARS_SOFT_RSS_MB_ENV,
            self._format_memory_mb(soft_budget_bytes),
        )
        return True

    def update(self) -> pd.DataFrame:
        self.logger.info(
            "Starting %s update: resolving Binance asset scope.",
            self.__class__.__name__,
        )
        self._resolve_asset_bindings()
        start_date_map = self._get_active_assets_and_start_dates()
        if not start_date_map:
            self.logger.warning(
                "No active Binance assets found for %s.", self.__class__.__name__
            )
            return pd.DataFrame()
        self.logger.info(
            "%s active Binance assets resolved for %s.",
            len(start_date_map),
            self.__class__.__name__,
        )

        update_ranges = self._calculate_update_ranges(start_date_map)
        if not update_ranges:
            self.logger.info(
                "%s has no pending Binance update ranges.", self.__class__.__name__
            )
            return pd.DataFrame()
        min_start = min(date_range[0] for date_range in update_ranges.values())
        max_end = max(date_range[-1] for date_range in update_ranges.values())
        self.logger.info(
            "%s update ranges calculated: %d assets, %s -> %s, batch_days=%d, workers=%d.",
            self.__class__.__name__,
            len(update_ranges),
            min_start.date(),
            max_end.date(),
            self._batch_update_days(),
            min(self._max_workers(), len(update_ranges)),
        )

        remaining_assets: deque[tuple[str, pd.DatetimeIndex]] = deque(
            update_ranges.items()
        )
        pending_frames_by_asset: OrderedDict[str, pd.DataFrame] = OrderedDict()
        merged_output: pd.DataFrame | None = None
        processed_assets = 0
        stop_requested = False

        if self._max_workers() == 1 or len(update_ranges) == 1:
            while remaining_assets:
                merged_output, stop_requested = self._should_stop_for_soft_rss(
                    context="before starting the next asset",
                    processed_assets=processed_assets,
                    remaining_assets=len(remaining_assets),
                    merged_output=merged_output,
                    pending_frames_by_asset=pending_frames_by_asset,
                )
                if stop_requested:
                    break

                unique_identifier, date_range = remaining_assets.popleft()
                self._log_asset_update_start(unique_identifier, date_range)
                frame = self._process_single_asset(
                    unique_identifier,
                    date_range,
                    limit_update_time=self.update_statistics.limit_update_time,
                )
                self._log_asset_update_finish(unique_identifier, frame)
                processed_assets += 1
                if not frame.empty:
                    pending_frames_by_asset[unique_identifier] = frame
                    merged_output = self._maybe_compact_pending_frames(
                        merged_output,
                        pending_frames_by_asset,
                    )
        else:
            max_workers = min(self._max_workers(), len(update_ranges))
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                in_flight: dict[Future[pd.DataFrame], str] = {}

                while remaining_assets or in_flight:
                    while (
                        remaining_assets
                        and len(in_flight) < max_workers
                        and not stop_requested
                    ):
                        merged_output, stop_requested = self._should_stop_for_soft_rss(
                            context="before submitting the next asset",
                            processed_assets=processed_assets,
                            remaining_assets=len(remaining_assets),
                            merged_output=merged_output,
                            pending_frames_by_asset=pending_frames_by_asset,
                        )
                        if stop_requested:
                            break

                        unique_identifier, date_range = remaining_assets.popleft()
                        self._log_asset_update_start(unique_identifier, date_range)
                        future = executor.submit(
                            self._process_single_asset,
                            unique_identifier,
                            date_range,
                            self.update_statistics.limit_update_time,
                        )
                        in_flight[future] = unique_identifier

                    if not in_flight:
                        break

                    done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
                    for future in done:
                        unique_identifier = in_flight.pop(future)
                        frame = future.result()
                        self._log_asset_update_finish(unique_identifier, frame)
                        processed_assets += 1
                        if not frame.empty:
                            pending_frames_by_asset[unique_identifier] = frame
                            merged_output = self._maybe_compact_pending_frames(
                                merged_output,
                                pending_frames_by_asset,
                            )

        if remaining_assets:
            self.logger.warning(
                "Skipped %d queued Binance assets in %s because memory-pressure limits stopped new scheduling.",
                len(remaining_assets),
                self.__class__.__name__,
            )

        merged_output = self._maybe_compact_pending_frames(
            merged_output,
            pending_frames_by_asset,
            force=True,
        )
        if merged_output is None or merged_output.empty:
            self.logger.info(
                "%s update completed with 0 rows.", self.__class__.__name__
            )
            return pd.DataFrame()
        self.logger.info(
            "%s update completed with %d rows.",
            self.__class__.__name__,
            len(merged_output),
        )
        return merged_output

    def _process_single_asset(
        self,
        unique_identifier: str,
        date_range: pd.DatetimeIndex,
        limit_update_time: dt.datetime | None,
    ) -> pd.DataFrame:
        raise NotImplementedError


class BinanceKlineBarsNode(BaseBinanceBarsNode):
    BATCH_UPDATE_DAYS = KLINE_BATCH_UPDATE_DAYS

    def __init__(self, config: BinanceKlineBarsConfig, *args, **kwargs):
        self.kline_config = config
        self.frequency_id = normalize_frequency_id(config.frequency_id)
        super().__init__(
            config=config,
            output_table=kline_bars_storage(self.frequency_id),
            *args,
            **kwargs,
        )

    def _process_single_asset(
        self,
        unique_identifier: str,
        date_range: pd.DatetimeIndex,
        limit_update_time: dt.datetime | None,
    ) -> pd.DataFrame:
        binding = self._resolve_asset_bindings()[unique_identifier]
        all_frames: list[pd.DataFrame] = []
        for chunk_date in kline_processing_chunks(date_range, self.frequency_id):
            location = kline_relative_location(
                source_kind=binding.source_kind,
                binance_symbol=binding.binance_symbol,
                frequency_id=self.frequency_id,
                chunk_date=chunk_date,
            )
            self.logger.info(
                "Processing Binance kline file for %s: %s",
                unique_identifier,
                location.relative_path,
            )
            try:
                materialized_file = materialize_raw_zip_file(
                    relative_path=location.relative_path,
                    primary_url=location.primary_url,
                    mirror_relative_paths=location.mirror_relative_paths,
                    logger=self.logger,
                )
            except MissingRawFile:
                self.logger.debug(
                    "No Binance kline file available for %s", location.primary_url
                )
                continue

            try:
                frame = _build_kline_frame_from_zip(
                    materialized_file.path,
                    csv_filename=location.csv_filename,
                )
            finally:
                materialized_file.cleanup()

            if frame.empty:
                self.logger.info(
                    "Completed Binance kline file for %s: %s produced 0 rows.",
                    unique_identifier,
                    location.relative_path,
                )
                if self._should_stop_current_asset_after_zip(
                    unique_identifier=unique_identifier,
                    location=location.relative_path,
                ):
                    break
                continue
            filtered = _filter_frame_to_requested_range(
                frame,
                date_range=date_range,
                limit_update_time=limit_update_time,
            )
            if not filtered.empty:
                all_frames.append(filtered)
            self.logger.info(
                "Completed Binance kline file for %s: %s produced %d filtered rows.",
                unique_identifier,
                location.relative_path,
                len(filtered),
            )
            if self._should_stop_current_asset_after_zip(
                unique_identifier=unique_identifier,
                location=location.relative_path,
            ):
                break

        if not all_frames:
            return pd.DataFrame()

        asset_frame = pd.concat(all_frames, axis=0)
        asset_frame["asset_identifier"] = unique_identifier
        return asset_frame.set_index("asset_identifier", append=True)


class BinanceTradeTimeBarsNode(BaseBinanceBarsNode):
    def __init__(self, config: BinanceTradeTimeBarsConfig, *args, **kwargs):
        self.trade_bars_config = config
        self.frequency_id = normalize_frequency_id(config.frequency_id)
        super().__init__(
            config=config,
            output_table=trade_time_bars_storage(self.frequency_id),
            *args,
            **kwargs,
        )

    def _batch_update_days(self) -> int:
        return _env_int(
            BINANCE_TRADES_BATCH_UPDATE_DAYS_ENV, DEFAULT_TRADE_BATCH_UPDATE_DAYS
        )

    def _trade_chunksize(self) -> int:
        return max(1_000, _env_int(BINANCE_TRADES_READ_CHUNK_ROWS_ENV, 250_000))

    def _process_single_asset(
        self,
        unique_identifier: str,
        date_range: pd.DatetimeIndex,
        limit_update_time: dt.datetime | None,
    ) -> pd.DataFrame:
        binding = self._resolve_asset_bindings()[unique_identifier]
        lower_bound, upper_bound = _range_window(
            date_range, limit_update_time=limit_update_time
        )
        upper_bound_inclusive = limit_update_time is not None
        asset_agg: dict[int, dict[str, float | int]] = {}
        for chunk in trade_processing_chunks(
            date_range, limit_update_time=limit_update_time
        ):
            location = trade_relative_location(
                source_kind=binding.source_kind,
                binance_symbol=binding.binance_symbol,
                chunk=chunk,
            )
            self.logger.info(
                "Processing Binance trade file for %s: %s",
                unique_identifier,
                location.relative_path,
            )
            try:
                materialized_file = materialize_raw_zip_file(
                    relative_path=location.relative_path,
                    primary_url=location.primary_url,
                    mirror_relative_paths=location.mirror_relative_paths,
                    logger=self.logger,
                )
            except MissingRawFile:
                self.logger.debug(
                    "No Binance trade file available for %s", location.primary_url
                )
                continue

            try:
                _accumulate_time_bar_rows_from_zip(
                    materialized_file.path,
                    csv_filename=location.csv_filename,
                    source_kind=binding.source_kind,
                    frequency_id=self.frequency_id,
                    chunksize=self._trade_chunksize(),
                    global_agg=asset_agg,
                    lower_bound=lower_bound,
                    upper_bound=upper_bound,
                    upper_bound_inclusive=upper_bound_inclusive,
                )
            finally:
                materialized_file.cleanup()

            self.logger.info(
                "Completed Binance trade file for %s: %s; aggregated bars=%d.",
                unique_identifier,
                location.relative_path,
                len(asset_agg),
            )

            if self._should_stop_current_asset_after_zip(
                unique_identifier=unique_identifier,
                location=location.relative_path,
            ):
                break

        if not asset_agg:
            return pd.DataFrame()

        asset_frame = _build_time_bar_frame_from_agg(
            global_agg=asset_agg,
            sec_per_bar=parse_frequency_seconds(self.frequency_id),
        )
        asset_frame = _filter_frame_to_requested_range(
            asset_frame,
            date_range=date_range,
            limit_update_time=limit_update_time,
        )
        if asset_frame.empty:
            return pd.DataFrame()
        asset_frame["asset_identifier"] = unique_identifier
        return asset_frame.set_index("asset_identifier", append=True)


class BinanceTradeImbalanceBarsNode(BaseBinanceBarsNode):
    def __init__(self, config: BinanceTradeImbalanceBarsConfig, *args, **kwargs):
        self.imbalance_config = config
        super().__init__(config=config, *args, **kwargs)

    @classmethod
    def _required_output_table(cls) -> type[BinanceTradeImbalanceBarsStorage]:
        return BinanceTradeImbalanceBarsStorage

    def _batch_update_days(self) -> int:
        return _env_int(
            BINANCE_TRADES_BATCH_UPDATE_DAYS_ENV, DEFAULT_TRADE_BATCH_UPDATE_DAYS
        )

    def _trade_chunksize(self) -> int:
        return max(1_000, _env_int(BINANCE_TRADES_READ_CHUNK_ROWS_ENV, 250_000))

    def _process_single_asset(
        self,
        unique_identifier: str,
        date_range: pd.DatetimeIndex,
        limit_update_time: dt.datetime | None,
    ) -> pd.DataFrame:
        binding = self._resolve_asset_bindings()[unique_identifier]
        state: _InformationBarState | None = None
        all_frames: list[pd.DataFrame] = []

        for chunk in trade_processing_chunks(
            date_range, limit_update_time=limit_update_time
        ):
            location = trade_relative_location(
                source_kind=binding.source_kind,
                binance_symbol=binding.binance_symbol,
                chunk=chunk,
            )
            self.logger.info(
                "Processing Binance trade imbalance file for %s: %s",
                unique_identifier,
                location.relative_path,
            )
            try:
                materialized_file = materialize_raw_zip_file(
                    relative_path=location.relative_path,
                    primary_url=location.primary_url,
                    mirror_relative_paths=location.mirror_relative_paths,
                    logger=self.logger,
                )
            except MissingRawFile:
                self.logger.debug(
                    "No Binance trade file available for %s", location.primary_url
                )
                continue

            try:
                frame, state = _build_information_bars_from_zip(
                    materialized_file.path,
                    csv_filename=location.csv_filename,
                    source_kind=binding.source_kind,
                    ema_alpha=self.imbalance_config.ema_alpha,
                    warmup_bars=self.imbalance_config.warmup_bars,
                    warmup_lookahead_trades=self.imbalance_config.warmup_lookahead_trades,
                    previous_state=state,
                    chunksize=self._trade_chunksize(),
                )
            finally:
                materialized_file.cleanup()

            self.logger.info(
                "Completed Binance trade imbalance file for %s: %s produced %d rows.",
                unique_identifier,
                location.relative_path,
                len(frame),
            )

            if frame.empty:
                if self._should_stop_current_asset_after_zip(
                    unique_identifier=unique_identifier,
                    location=location.relative_path,
                ):
                    break
                continue
            filtered = _filter_frame_to_requested_range(
                frame,
                date_range=date_range,
                limit_update_time=limit_update_time,
            )
            if not filtered.empty:
                all_frames.append(filtered)
            if self._should_stop_current_asset_after_zip(
                unique_identifier=unique_identifier,
                location=location.relative_path,
            ):
                break

        if not all_frames:
            return pd.DataFrame()

        asset_frame = pd.concat(all_frames, axis=0)
        asset_frame["asset_identifier"] = unique_identifier
        return asset_frame.set_index("asset_identifier", append=True)


__all__ = [
    "BinanceBarsBaseConfig",
    "BinanceKlineBarsConfig",
    "BinanceKlineBarsNode",
    "BinanceTradeImbalanceBarsConfig",
    "BinanceTradeImbalanceBarsNode",
    "BinanceTradeTimeBarsConfig",
    "BinanceTradeTimeBarsNode",
]
