"""Canonical signal adapter from currency weights to Binance Futures."""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import pandas as pd
from msm_portfolios.configuration import PortfolioConfigBaseModel
from msm_portfolios.data_nodes import SignalWeights
from msm_portfolios.data_nodes.constants import ASSET_IDENTIFIER, SIGNAL_UID
from msm_portfolios.data_nodes.signals.storage import SignalWeightsStorage
from pydantic import Field, field_validator

from mainsequence.meta_tables import TimeIndexTableRef, TimeIndexTableUpdater

from .exposure import (
    BinancePortfolioExposureMapping,
    resolve_usdm_perpetual_exposure_mappings,
)


class BinancePortfolioExposureSignalConfig(PortfolioConfigBaseModel):
    """Hash-bearing identity for one derived portfolio exposure signal."""

    source_signal_uid: str = Field(min_length=1)
    exposure_type: Literal["usdm_perpetual"] = "usdm_perpetual"
    valuation_quote_asset_uid: str = Field(min_length=1)

    @field_validator("source_signal_uid", "valuation_quote_asset_uid")
    @classmethod
    def require_nonempty_identity(cls, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("Exposure signal identity fields must not be empty.")
        return normalized


def build_exposure_mapped_signal_frame(
    source_signal_frame: pd.DataFrame,
    *,
    source_signal_uid: str,
    mappings: Sequence[BinancePortfolioExposureMapping],
    last_published_at: Any | None = None,
) -> pd.DataFrame:
    """Map canonical source rows without changing timestamps, weights, or zero rows."""

    if source_signal_frame is None or source_signal_frame.empty:
        return pd.DataFrame()
    flat = source_signal_frame.copy().reset_index()
    required = {"time_index", SIGNAL_UID, ASSET_IDENTIFIER, "signal_weight"}
    missing = sorted(required - set(flat.columns))
    if missing:
        raise ValueError("Source signal rows are missing: " + ", ".join(missing))
    flat["time_index"] = pd.to_datetime(flat["time_index"], utc=True).astype(
        "datetime64[ns, UTC]"
    )
    flat[SIGNAL_UID] = flat[SIGNAL_UID].map(str)
    flat[ASSET_IDENTIFIER] = flat[ASSET_IDENTIFIER].map(str)
    unexpected_signals = sorted(set(flat[SIGNAL_UID]) - {str(source_signal_uid)})
    if unexpected_signals:
        raise ValueError(
            "Exposure mapping received rows from unexpected signals: "
            + ", ".join(unexpected_signals)
        )
    if last_published_at is not None:
        last = pd.Timestamp(last_published_at)
        last = last.tz_localize("UTC") if last.tzinfo is None else last.tz_convert("UTC")
        flat = flat[flat["time_index"] > last]
    if flat.empty:
        return pd.DataFrame()

    duplicate_source = flat.duplicated(
        subset=["time_index", SIGNAL_UID, ASSET_IDENTIFIER], keep=False
    )
    if duplicate_source.any():
        raise ValueError("Source signal contains duplicate canonical coordinates.")

    mapping_by_source = {
        mapping.source_currency_identifier: mapping.held_asset_identifier
        for mapping in mappings
    }
    if len(mapping_by_source) != len(mappings):
        raise ValueError("Exposure mappings contain duplicate source currencies.")
    missing_mappings = sorted(set(flat[ASSET_IDENTIFIER]) - set(mapping_by_source))
    if missing_mappings:
        raise ValueError(
            "Exposure mappings do not cover source signal currencies: "
            + ", ".join(missing_mappings)
        )
    weights = pd.to_numeric(flat["signal_weight"], errors="raise").astype("float64")
    if not all(math.isfinite(value) for value in weights):
        raise ValueError("Source signal weights must be finite.")

    flat[ASSET_IDENTIFIER] = flat[ASSET_IDENTIFIER].map(mapping_by_source)
    duplicate_targets = flat.duplicated(
        subset=["time_index", ASSET_IDENTIFIER], keep=False
    )
    if duplicate_targets.any():
        raise ValueError("Exposure mappings collapse source currencies onto one held Asset.")
    return (
        flat[["time_index", ASSET_IDENTIFIER, "signal_weight"]]
        .set_index(["time_index", ASSET_IDENTIFIER])
        .sort_index()
    )


class BinancePortfolioExposureSignal(SignalWeights):
    """Publish Future-keyed weights derived from one canonical currency signal."""

    @property
    def exposure_config(self) -> BinancePortfolioExposureSignalConfig:
        config = self.signal_configuration
        if not isinstance(config, BinancePortfolioExposureSignalConfig):
            raise TypeError(
                "BinancePortfolioExposureSignal requires "
                "BinancePortfolioExposureSignalConfig."
            )
        return config

    def set_source_signal(
        self,
        source: TimeIndexTableUpdater | TimeIndexTableRef,
    ) -> "BinancePortfolioExposureSignal":
        if not isinstance(source, (TimeIndexTableUpdater, TimeIndexTableRef)):
            raise TypeError(
                "source_signal must be a TimeIndexTableUpdater or TimeIndexTableRef."
            )
        self._source_signal = source
        return self

    @property
    def source_signal(self) -> TimeIndexTableUpdater | TimeIndexTableRef:
        source = getattr(self, "_source_signal", None)
        if source is None:
            source = TimeIndexTableRef.from_uid(
                str(SignalWeightsStorage.get_time_index_meta_table().uid)
            )
            self._source_signal = source
        return source

    def dependencies(self) -> dict[str, TimeIndexTableUpdater | TimeIndexTableRef]:
        return {"source_signal": self.source_signal}

    def set_exposure_mappings(
        self,
        mappings: Sequence[BinancePortfolioExposureMapping],
    ) -> "BinancePortfolioExposureSignal":
        normalized = tuple(mappings)
        if not normalized:
            raise ValueError("Exposure signal mappings must not be empty.")
        self._exposure_mappings = normalized
        return self

    def set_source_maximum_forward_fill_seconds(
        self,
        value: int,
    ) -> "BinancePortfolioExposureSignal":
        normalized = int(value)
        if normalized <= 0:
            raise ValueError("maximum forward fill must be positive.")
        self._source_maximum_forward_fill_seconds = normalized
        return self

    def maximum_forward_fill(self) -> dt.timedelta:
        seconds = getattr(self, "_source_maximum_forward_fill_seconds", None)
        if seconds is None:
            raise ValueError(
                "Exposure signal requires the source signal forward-fill bound."
            )
        return dt.timedelta(seconds=seconds)

    def get_asset_list(self) -> list[str] | None:
        mappings = getattr(self, "_exposure_mappings", None)
        if mappings is None:
            return None
        return [mapping.held_asset_identifier for mapping in mappings]

    def _last_published_at(self) -> pd.Timestamp | None:
        frame = self.get_last_observation(
            dimension_filters={SIGNAL_UID: [self.signal_uid]}
        )
        if frame is None or frame.empty:
            return None
        return pd.Timestamp(frame.index.get_level_values("time_index").max())

    def _source_rows(self, last_published_at: pd.Timestamp | None) -> pd.DataFrame:
        kwargs: dict[str, Any] = {
            "dimension_filters": {
                SIGNAL_UID: [self.exposure_config.source_signal_uid]
            }
        }
        if last_published_at is not None:
            kwargs.update(
                {
                    "start_date": last_published_at,
                    "great_or_equal": True,
                }
            )
        frame = self.source_signal.get_df_between_dates(**kwargs)
        return pd.DataFrame() if frame is None else frame

    def _quote_asset(self) -> Any:
        from msm.api.assets import Asset

        quote = Asset.get_by_uid(self.exposure_config.valuation_quote_asset_uid)
        if quote is None:
            raise LookupError(
                "Exposure signal valuation quote Asset does not exist: "
                f"{self.exposure_config.valuation_quote_asset_uid}"
            )
        return quote

    def _calculate_signal_weights(self) -> pd.DataFrame:
        last_published_at = self._last_published_at()
        source = self._source_rows(last_published_at)
        if source.empty:
            return pd.DataFrame()
        source_assets = sorted(
            set(source.index.get_level_values(ASSET_IDENTIFIER).astype(str))
        )
        mappings = getattr(self, "_exposure_mappings", None)
        if mappings is None:
            mappings = resolve_usdm_perpetual_exposure_mappings(
                source_assets,
                valuation_quote_asset=self._quote_asset(),
            )
            self._exposure_mappings = mappings
        return build_exposure_mapped_signal_frame(
            source,
            source_signal_uid=self.exposure_config.source_signal_uid,
            mappings=mappings,
            last_published_at=last_published_at,
        )

    def get_explanation(self) -> str:
        return (
            "Binance USD-M perpetual exposure mapping for source signal "
            f"{self.exposure_config.source_signal_uid}."
        )


def build_portfolio_exposure_signal(
    configuration: Any,
    *,
    source_signal_uid: str,
    source_signal: TimeIndexTableUpdater | TimeIndexTableRef | None = None,
    mappings: Sequence[BinancePortfolioExposureMapping] | None = None,
    maximum_forward_fill_seconds: int,
    namespace: str | None = None,
) -> BinancePortfolioExposureSignal:
    """Build the derived signal without exposing any canonical table UID."""

    signal = BinancePortfolioExposureSignal.from_signal_configuration(
        BinancePortfolioExposureSignalConfig(
            source_signal_uid=str(source_signal_uid),
            exposure_type="usdm_perpetual",
            valuation_quote_asset_uid=str(configuration.valuation_quote_asset_uid),
        ),
        namespace=namespace,
    )
    signal.set_source_maximum_forward_fill_seconds(maximum_forward_fill_seconds)
    if source_signal is not None:
        signal.set_source_signal(source_signal)
    if mappings is not None:
        signal.set_exposure_mappings(mappings)
    return signal


__all__ = [
    "BinancePortfolioExposureSignal",
    "BinancePortfolioExposureSignalConfig",
    "build_exposure_mapped_signal_frame",
    "build_portfolio_exposure_signal",
]
