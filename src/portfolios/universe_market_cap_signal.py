"""Canonical pure market-cap signal for connector-owned Asset Universes."""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import pandas as pd
from msm_portfolios.configuration import PortfolioConfigBaseModel
from msm_portfolios.time_index import SignalWeights
from msm_portfolios.time_index.constants import ASSET_IDENTIFIER, SIGNAL_UID
from pydantic import Field, field_validator

from metatables import TimeIndexTableRef, TimeIndexTableUpdater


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


class BinanceDerivedUniverseMarketCapSignalConfig(PortfolioConfigBaseModel):
    """Semantic identity of a signal already keyed by derived target Assets."""

    derived_universe_uid: str = Field(description="Materialized DerivedUniverse UID.")
    weighting_method: Literal["market_cap"] = "market_cap"
    maximum_forward_fill_seconds: int = Field(default=172_800, gt=0)

    @field_validator("derived_universe_uid")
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


def build_derived_market_cap_signal_frame(
    market_cap_frame: pd.DataFrame,
    *,
    target_identifier_by_source: Mapping[str, str],
    previous_target_identifiers: Sequence[str] = (),
    required_observation_at: Any | None = None,
    last_published_at: Any | None = None,
) -> pd.DataFrame:
    """Weight source currencies and emit the same weights on derived target Assets."""

    source_to_target = {
        str(source): str(target)
        for source, target in target_identifier_by_source.items()
    }
    if not source_to_target:
        raise ValueError("Derived Universe mappings must not be empty.")
    if len(set(source_to_target.values())) != len(source_to_target):
        raise ValueError("Derived Universe mappings collapse onto a duplicate target Asset.")
    frame = build_market_cap_signal_frame(
        market_cap_frame,
        current_asset_identifiers=sorted(source_to_target),
        required_observation_at=required_observation_at,
        last_published_at=last_published_at,
    )
    if frame.empty:
        return frame
    flat = frame.reset_index()
    flat[ASSET_IDENTIFIER] = flat[ASSET_IDENTIFIER].map(source_to_target)
    selected_time = flat["time_index"].max()
    removed = sorted(
        set(map(str, previous_target_identifiers)) - set(source_to_target.values())
    )
    if removed:
        flat = pd.concat(
            [
                flat,
                pd.DataFrame(
                    {
                        "time_index": [selected_time] * len(removed),
                        ASSET_IDENTIFIER: removed,
                        "signal_weight": [0.0] * len(removed),
                    }
                ),
            ],
            ignore_index=True,
        )
    return flat.set_index(["time_index", ASSET_IDENTIFIER]).sort_index()


class _SignalReadByPortfolios(SignalWeights):
    """A signal its own Job computes, and every portfolio's run only reads.

    ms-markets runs a computed signal as a node of its portfolio's graph. This connector's signal
    Job plans the Universe and ingests the market caps of one observation before it computes the
    weights, so a portfolio's run has no observation to add: the node writes nothing there, and the
    rebalance reads the rows the Job wrote.
    """

    _portfolio_asset_identifiers: tuple[str, ...] | None = None

    def read_in_portfolio(self, asset_identifiers: Sequence[str]) -> "_SignalReadByPortfolios":
        """Run in a portfolio's graph, which reads the weights of ``asset_identifiers``.

        They are every Asset the signal ever weighted, not only its current members: a first run
        rebalances the signal's whole history. They do not enter the signal's identity.
        """
        assets = tuple(sorted({str(value) for value in asset_identifiers}))
        if not assets:
            raise ValueError("A portfolio reads the weights of at least one Asset.")
        self._portfolio_asset_identifiers = assets
        return self

    def get_asset_list(self) -> list[str] | None:
        if self._portfolio_asset_identifiers is not None:
            return list(self._portfolio_asset_identifiers)
        return self._computed_asset_list()

    def _calculate_signal_weights(self) -> pd.DataFrame:
        if self._portfolio_asset_identifiers is not None:
            return pd.DataFrame()
        return self._compute_observation()

    def _computed_asset_list(self) -> list[str] | None:
        raise NotImplementedError

    def _compute_observation(self) -> pd.DataFrame:
        raise NotImplementedError


class BinanceUniverseMarketCapSignal(_SignalReadByPortfolios):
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

    def _computed_asset_list(self) -> list[str] | None:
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

    def _compute_observation(self) -> pd.DataFrame:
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


class BinanceDerivedUniverseMarketCapSignal(_SignalReadByPortfolios):
    """Publish market-cap weights directly on materialized derived target Assets."""

    @property
    def market_cap_config(self) -> BinanceDerivedUniverseMarketCapSignalConfig:
        config = self.signal_configuration
        if not isinstance(config, BinanceDerivedUniverseMarketCapSignalConfig):
            raise TypeError(
                "BinanceDerivedUniverseMarketCapSignal requires its Derived Universe config."
            )
        return config

    def maximum_forward_fill(self) -> dt.timedelta:
        return dt.timedelta(seconds=self.market_cap_config.maximum_forward_fill_seconds)

    def set_market_cap_source(
        self, source: TimeIndexTableUpdater | TimeIndexTableRef
    ) -> "BinanceDerivedUniverseMarketCapSignal":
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

    def _active_mappings(self) -> list[Any]:
        from src.universes.derived_registry import (
            get_derived_universe,
            list_derived_universe_mappings,
        )

        derived = get_derived_universe(self.market_cap_config.derived_universe_uid)
        if derived is None:
            raise LookupError(
                f"Derived Universe {self.market_cap_config.derived_universe_uid} does not exist."
            )
        if derived.is_locked:
            raise ValueError(f"Derived Universe {derived.uid!s} is locked.")
        mappings = list_derived_universe_mappings(derived.uid, active_only=True)
        if derived.last_materialized_at is None or not mappings:
            raise ValueError(
                f"Derived Universe {derived.uid!s} has not been materialized with target Assets."
            )
        return mappings

    def set_runtime_observation(
        self,
        *,
        observed_at: Any,
        asset_identifiers: Sequence[str],
    ) -> "BinanceDerivedUniverseMarketCapSignal":
        assets = sorted({str(value) for value in asset_identifiers})
        if not assets:
            raise ValueError("Runtime signal scope must not be empty.")
        self._runtime_observed_at = _utc_ns(observed_at)
        self._runtime_asset_identifiers = assets
        return self

    def _computed_asset_list(self) -> list[str] | None:
        runtime_assets = getattr(self, "_runtime_asset_identifiers", None)
        if runtime_assets is not None:
            return list(runtime_assets)
        targets = sorted(row.target_asset_identifier for row in self._active_mappings())
        return targets or None

    def _previous_observation(self) -> pd.DataFrame:
        frame = self.get_last_observation(
            dimension_filters={SIGNAL_UID: [self.signal_uid]}
        )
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
                {"coordinate": {ASSET_IDENTIFIER: identifier}} for identifier in assets
            ]
        )

    def _compute_observation(self) -> pd.DataFrame:
        mappings = self._active_mappings()
        source_to_target = {
            row.source_asset_identifier: row.target_asset_identifier for row in mappings
        }
        targets = set(source_to_target.values())
        runtime_assets = getattr(self, "_runtime_asset_identifiers", None)
        if runtime_assets is not None and set(runtime_assets) != targets:
            raise ValueError("Runtime signal scope does not match Derived Universe membership.")
        previous = self._previous_observation()
        previous_targets: set[str] = set()
        last_published_at = None
        if not previous.empty:
            previous_targets = set(
                previous.index.get_level_values(ASSET_IDENTIFIER).astype(str)
            )
            last_published_at = previous.index.get_level_values("time_index").max()
        source_assets = sorted(source_to_target)
        return build_derived_market_cap_signal_frame(
            self._market_cap_observation(source_assets),
            target_identifier_by_source=source_to_target,
            previous_target_identifiers=sorted(previous_targets),
            required_observation_at=getattr(self, "_runtime_observed_at", None),
            last_published_at=last_published_at,
        )

    def get_explanation(self) -> str:
        return (
            "Pure market-cap weights projected through Derived Universe "
            f"{self.market_cap_config.derived_universe_uid}."
        )


def build_universe_market_cap_signal(
    configuration: Any,
    *,
    market_cap_source: TimeIndexTableUpdater | TimeIndexTableRef | None = None,
    observed_at: Any | None = None,
    asset_identifiers: Sequence[str] | None = None,
    namespace: str | None = None,
) -> BinanceUniverseMarketCapSignal | BinanceDerivedUniverseMarketCapSignal:
    """The configuration's signal, which writes this connector's own signal table and publishes.

    Its ``signal_uid`` depends on its class and configuration only, never on the table.
    """
    from .series_instances import BinanceSignalWeightsStorage

    output_table = BinanceSignalWeightsStorage
    if getattr(configuration, "derived_universe_uid", None) is not None:
        signal = BinanceDerivedUniverseMarketCapSignal.from_signal_configuration(
            BinanceDerivedUniverseMarketCapSignalConfig(
                derived_universe_uid=str(configuration.derived_universe_uid),
                weighting_method=configuration.weighting_method,
                maximum_forward_fill_seconds=configuration.maximum_forward_fill_seconds,
            ),
            namespace=namespace,
            output_table=output_table,
        )
    else:
        signal = BinanceUniverseMarketCapSignal.from_signal_configuration(
            BinanceUniverseMarketCapSignalConfig(
                universe_uid=str(configuration.universe_uid),
                weighting_method=configuration.weighting_method,
                maximum_forward_fill_seconds=configuration.maximum_forward_fill_seconds,
            ),
            namespace=namespace,
            output_table=output_table,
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
    "BinanceDerivedUniverseMarketCapSignal",
    "BinanceDerivedUniverseMarketCapSignalConfig",
    "build_derived_market_cap_signal_frame",
    "build_market_cap_signal_frame",
    "build_universe_market_cap_signal",
]
