"""Canonical pure market-cap signal for connector-owned Asset Universes."""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from typing import Any, Literal

import pandas as pd
from msm_portfolios.configuration import PortfolioConfigBaseModel
from msm_portfolios.data_nodes import SignalWeights
from msm_portfolios.data_nodes.constants import ASSET_IDENTIFIER, SIGNAL_UID
from pydantic import Field, field_validator

from mainsequence.meta_tables import TimeIndexTableRef, TimeIndexTableUpdater


class BinanceUniverseMarketCapSignalConfig(PortfolioConfigBaseModel):
    """Semantic identity of one Universe-backed market-cap signal."""

    universe_uid: str = Field(description="Registered AssetUniverse UID.")
    weighting_method: Literal["market_cap"] = Field(
        default="market_cap", description="Pure proportional market-cap weighting."
    )
    maximum_forward_fill_seconds: int = Field(
        default=172_800,
        gt=0,
        description="Maximum validity of a signal observation in seconds.",
    )

    @field_validator("universe_uid")
    @classmethod
    def _require_uid(cls, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("UID values must not be empty.")
        return normalized


def _utc_ns(value: Any) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    timestamp = (
        timestamp.tz_localize("UTC") if timestamp.tz is None else timestamp.tz_convert("UTC")
    )
    return pd.Timestamp(timestamp.to_datetime64().astype("datetime64[ns]"), tz="UTC")


def build_market_cap_signal_frame(
    market_cap_frame: pd.DataFrame,
    *,
    current_asset_identifiers: Sequence[str],
    previous_asset_identifiers: Sequence[str] = (),
    required_observation_at: Any | None = None,
    last_published_at: Any | None = None,
) -> pd.DataFrame:
    """Validate one complete batch and produce proportional weights plus liquidation zeros."""
    current = tuple(sorted({str(value) for value in current_asset_identifiers}))
    if not current:
        raise ValueError("The unlocked Asset Universe has no currency members.")
    if market_cap_frame is None or market_cap_frame.empty:
        raise ValueError("No market-cap observations are available for the current Universe.")

    flat = market_cap_frame.copy().reset_index()
    required_columns = {"time_index", ASSET_IDENTIFIER, "market_cap"}
    missing_columns = sorted(required_columns - set(flat.columns))
    if missing_columns:
        raise ValueError(
            "Market-cap observations are missing columns: " + ", ".join(missing_columns)
        )
    flat["time_index"] = pd.to_datetime(flat["time_index"], utc=True).astype("datetime64[ns, UTC]")
    flat[ASSET_IDENTIFIER] = flat[ASSET_IDENTIFIER].map(str)
    if required_observation_at is not None:
        selected_time = _utc_ns(required_observation_at)
        flat = flat[flat["time_index"] == selected_time]
    else:
        selected_time = flat["time_index"].max()
        flat = flat[flat["time_index"] == selected_time]

    if last_published_at is not None and selected_time <= _utc_ns(last_published_at):
        return pd.DataFrame()
    duplicate_mask = flat.duplicated(subset=["time_index", ASSET_IDENTIFIER], keep=False)
    if duplicate_mask.any():
        duplicates = sorted(flat.loc[duplicate_mask, ASSET_IDENTIFIER].unique())
        raise ValueError(
            "Market-cap batch has duplicate asset coordinates: " + ", ".join(duplicates)
        )

    observed = set(flat[ASSET_IDENTIFIER])
    expected = set(current)
    if observed != expected:
        missing = sorted(expected - observed)
        unexpected = sorted(observed - expected)
        details: list[str] = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if unexpected:
            details.append("unexpected: " + ", ".join(unexpected))
        raise ValueError(
            "Market-cap batch does not exactly match the current Universe ("
            + "; ".join(details)
            + ")."
        )

    values = flat.set_index(ASSET_IDENTIFIER)["market_cap"].astype(float)
    invalid = sorted(
        asset for asset, value in values.items() if not math.isfinite(value) or value < 0
    )
    if invalid:
        raise ValueError("Market-cap batch contains invalid values for: " + ", ".join(invalid))
    total = float(values.sum())
    if not math.isfinite(total) or total <= 0:
        raise ValueError("Market-cap batch total must be finite and strictly positive.")

    weights = {asset: float(values.loc[asset]) / total for asset in current}
    for removed in sorted(set(map(str, previous_asset_identifiers)) - expected):
        weights[removed] = 0.0
    time_index = pd.DatetimeIndex(
        [selected_time] * len(weights), name="time_index", dtype="datetime64[ns, UTC]"
    )
    return pd.DataFrame(
        {"signal_weight": list(weights.values())},
        index=pd.MultiIndex.from_arrays(
            [time_index, list(weights)], names=["time_index", ASSET_IDENTIFIER]
        ),
    ).sort_index()


class BinanceUniverseMarketCapSignal(SignalWeights):
    """Publish one complete current-Universe market-cap observation to canonical storage."""

    @property
    def market_cap_config(self) -> BinanceUniverseMarketCapSignalConfig:
        config = self.signal_configuration
        if not isinstance(config, BinanceUniverseMarketCapSignalConfig):
            raise TypeError(
                "BinanceUniverseMarketCapSignal requires BinanceUniverseMarketCapSignalConfig."
            )
        return config

    def maximum_forward_fill(self) -> dt.timedelta:
        return dt.timedelta(seconds=self.market_cap_config.maximum_forward_fill_seconds)

    def set_market_cap_source(
        self, source: TimeIndexTableUpdater | TimeIndexTableRef
    ) -> "BinanceUniverseMarketCapSignal":
        if not isinstance(source, (TimeIndexTableUpdater, TimeIndexTableRef)):
            raise TypeError(
                "market_cap_source must be a TimeIndexTableUpdater or TimeIndexTableRef."
            )
        self._market_cap_source = source
        return self

    @property
    def market_cap_source(self) -> TimeIndexTableUpdater | TimeIndexTableRef:
        source = getattr(self, "_market_cap_source", None)
        if source is None:
            from src.data_nodes.base_currency_market_cap import BaseCurrencyMarketCapStorage

            source = TimeIndexTableRef.from_uid(
                str(BaseCurrencyMarketCapStorage.get_time_index_meta_table().uid)
            )
            self._market_cap_source = source
        return source

    def dependencies(self) -> dict[str, TimeIndexTableUpdater | TimeIndexTableRef]:
        return {"market_cap_source": self.market_cap_source}

    def set_runtime_asset_list(
        self, asset_identifiers: Sequence[str]
    ) -> "BinanceUniverseMarketCapSignal":
        """Attach an already-published current signal scope without changing identity."""
        assets = sorted({str(value) for value in asset_identifiers})
        if not assets:
            raise ValueError("Runtime signal scope must not be empty.")
        self._runtime_asset_identifiers = assets
        return self

    def set_runtime_observation(
        self,
        *,
        observed_at: Any,
        asset_identifiers: Sequence[str],
    ) -> "BinanceUniverseMarketCapSignal":
        assets = sorted({str(value) for value in asset_identifiers})
        if not assets:
            raise ValueError("Runtime signal scope must not be empty.")
        self._runtime_observed_at = _utc_ns(observed_at)
        self._runtime_asset_identifiers = assets
        return self

    def get_asset_list(self) -> list[str] | None:
        runtime_assets = getattr(self, "_runtime_asset_identifiers", None)
        if runtime_assets is not None:
            return list(runtime_assets)
        from src.universes.materialized import list_asset_universe_assets

        rows = list_asset_universe_assets(self.market_cap_config.universe_uid)
        assets = sorted(
            str(row["unique_identifier"])
            for row in rows
            if str(row.get("asset_type", "")) == "currency"
        )
        return assets or None

    def _previous_observation(self) -> pd.DataFrame:
        frame = self.get_last_observation(dimension_filters={SIGNAL_UID: [self.signal_uid]})
        return pd.DataFrame() if frame is None else frame

    def _market_cap_observation(self, assets: Sequence[str]) -> pd.DataFrame:
        observed_at = getattr(self, "_runtime_observed_at", None)
        if observed_at is not None:
            return self.market_cap_source.get_df_between_dates(
                start_date=observed_at,
                end_date=observed_at,
                dimension_filters={ASSET_IDENTIFIER: list(assets)},
            )
        return self.market_cap_source.get_last_observation(
            dimension_range_map=[
                {"coordinate": {ASSET_IDENTIFIER: asset_identifier}} for asset_identifier in assets
            ]
        )

    def _calculate_signal_weights(self) -> pd.DataFrame:
        from src.universes import get_asset_universe, get_universe_source
        from src.universes.materialized import list_asset_universe_assets

        universe = get_asset_universe(self.market_cap_config.universe_uid)
        if universe is None:
            raise LookupError(
                f"Asset Universe {self.market_cap_config.universe_uid} does not exist."
            )
        if universe.is_locked:
            raise ValueError(f"Asset Universe {self.market_cap_config.universe_uid} is locked.")
        source = get_universe_source(universe.source_uid)
        if source is None or not source.enabled:
            raise ValueError("The Asset Universe source is disabled.")
        membership_rows = list_asset_universe_assets(universe.uid)
        wrong_types = sorted(
            str(row["unique_identifier"])
            for row in membership_rows
            if str(row.get("asset_type", "")) != "currency"
        )
        if wrong_types:
            raise ValueError(
                "Market-cap signal Universes may contain only currency Assets: "
                + ", ".join(wrong_types)
            )
        assets = [str(row["unique_identifier"]) for row in membership_rows]
        runtime_assets = getattr(self, "_runtime_asset_identifiers", None)
        if runtime_assets is not None and set(runtime_assets) != set(assets):
            raise ValueError("Runtime signal scope does not match current Universe membership.")
        previous = self._previous_observation()
        previous_assets: list[str] = []
        last_published_at = None
        if not previous.empty:
            previous_assets = sorted(
                set(previous.index.get_level_values(ASSET_IDENTIFIER).astype(str))
            )
            last_published_at = previous.index.get_level_values("time_index").max()
        return build_market_cap_signal_frame(
            self._market_cap_observation(assets),
            current_asset_identifiers=assets,
            previous_asset_identifiers=previous_assets,
            required_observation_at=getattr(self, "_runtime_observed_at", None),
            last_published_at=last_published_at,
        )

    def get_explanation(self) -> str:
        return (
            f"Pure proportional market-cap weights for Asset Universe "
            f"{self.market_cap_config.universe_uid}."
        )


def build_universe_market_cap_signal(
    configuration: Any,
    *,
    market_cap_source: TimeIndexTableUpdater | TimeIndexTableRef | None = None,
    observed_at: Any | None = None,
    asset_identifiers: Sequence[str] | None = None,
    namespace: str | None = None,
) -> BinanceUniverseMarketCapSignal:
    signal = BinanceUniverseMarketCapSignal.from_signal_configuration(
        BinanceUniverseMarketCapSignalConfig(
            universe_uid=str(configuration.universe_uid),
            weighting_method=configuration.weighting_method,
            maximum_forward_fill_seconds=configuration.maximum_forward_fill_seconds,
        ),
        namespace=namespace,
    )
    if market_cap_source is not None:
        signal.set_market_cap_source(market_cap_source)
    if observed_at is not None:
        if asset_identifiers is None:
            raise ValueError("asset_identifiers are required with observed_at.")
        signal.set_runtime_observation(
            observed_at=observed_at,
            asset_identifiers=asset_identifiers,
        )
    return signal


__all__ = [
    "BinanceUniverseMarketCapSignal",
    "BinanceUniverseMarketCapSignalConfig",
    "build_market_cap_signal_frame",
    "build_universe_market_cap_signal",
]
