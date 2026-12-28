"""Bounded reads of market-cap signal observations from this connector's own signal table."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

import pandas as pd
from msm_portfolios.time_index import ASSET_IDENTIFIER, SIGNAL_UID

from metatables import TimeIndexTableRef


@dataclass(frozen=True, slots=True)
class SignalObservationAsset:
    asset_identifier: str
    weights: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class SignalObservationMatrix:
    signal_uid: str
    time_indexes: tuple[dt.datetime, ...]
    assets: tuple[SignalObservationAsset, ...]
    historical_asset_identifiers: tuple[str, ...] = ()

    def summary(self) -> dict[str, Any]:
        return {
            "signal_uid": self.signal_uid,
            "time_indexes": [
                value.isoformat().replace("+00:00", "Z") for value in self.time_indexes
            ],
            "assets": [
                {"asset_identifier": asset.asset_identifier, "weights": list(asset.weights)}
                for asset in self.assets
            ],
        }


@dataclass(frozen=True, slots=True)
class SignalObservationBounds:
    signal_uid: str
    first_observation_at: dt.datetime | None
    last_observation_at: dt.datetime | None
    observation_count: int


def _signal_reader() -> TimeIndexTableRef:
    """The signal table itself: a reader is no update, so it has none registered to read by."""

    from src.assets.msm_runtime import create_portfolio_markets_runtime

    from .series_instances import BinanceSignalWeightsStorage

    create_portfolio_markets_runtime()
    return TimeIndexTableRef.from_uid(
        str(BinanceSignalWeightsStorage.get_time_index_meta_table().uid)
    )


def _normalize(frame: pd.DataFrame | None) -> pd.DataFrame:
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["time_index", SIGNAL_UID, ASSET_IDENTIFIER, "signal_weight"])
    flat = frame.copy().reset_index()
    flat["time_index"] = pd.to_datetime(flat["time_index"], utc=True)
    flat[SIGNAL_UID] = flat[SIGNAL_UID].map(str)
    flat[ASSET_IDENTIFIER] = flat[ASSET_IDENTIFIER].map(str)
    return flat.sort_values(["time_index", ASSET_IDENTIFIER], kind="stable")


def read_signal_observation_matrix(
    *,
    signal_uid: str,
    observation_limit: int = 100,
) -> SignalObservationMatrix:
    if not 1 <= int(observation_limit) <= 1000:
        raise ValueError("observation_limit must be between 1 and 1000.")
    frame = _normalize(
        _signal_reader().get_df_between_dates(
            dimension_filters={SIGNAL_UID: [str(signal_uid)]}
        )
    )
    if frame.empty:
        return SignalObservationMatrix(str(signal_uid), (), ())
    historical_asset_identifiers = tuple(sorted(frame[ASSET_IDENTIFIER].drop_duplicates()))
    selected_times = tuple(
        sorted(frame["time_index"].drop_duplicates().tolist(), reverse=True)[:observation_limit]
    )
    selected_times = tuple(sorted(selected_times))
    selected = frame[frame["time_index"].isin(selected_times)]
    wide = selected.pivot(
        index=ASSET_IDENTIFIER, columns="time_index", values="signal_weight"
    ).reindex(columns=list(selected_times), fill_value=0.0)
    assets = tuple(
        SignalObservationAsset(str(asset), tuple(float(value) for value in row.fillna(0.0)))
        for asset, row in wide.sort_index().iterrows()
    )
    return SignalObservationMatrix(
        signal_uid=str(signal_uid),
        time_indexes=tuple(pd.Timestamp(value).to_pydatetime() for value in selected_times),
        assets=assets,
        historical_asset_identifiers=historical_asset_identifiers,
    )


def read_signal_observation_bounds(*, signal_uid: str) -> SignalObservationBounds:
    frame = _normalize(
        _signal_reader().get_df_between_dates(
            dimension_filters={SIGNAL_UID: [str(signal_uid)]}
        )
    )
    if frame.empty:
        return SignalObservationBounds(str(signal_uid), None, None, 0)
    times = frame["time_index"].drop_duplicates().sort_values()
    return SignalObservationBounds(
        signal_uid=str(signal_uid),
        first_observation_at=pd.Timestamp(times.iloc[0]).to_pydatetime(),
        last_observation_at=pd.Timestamp(times.iloc[-1]).to_pydatetime(),
        observation_count=len(times),
    )


__all__ = [
    "SignalObservationAsset",
    "SignalObservationBounds",
    "SignalObservationMatrix",
    "read_signal_observation_bounds",
    "read_signal_observation_matrix",
]
