"""Project adapter for the ms-markets MarketCap signal.

The installed ``msm_portfolios`` MarketCap signal reads signal update statistics as if
``asset_identifier`` were the first identity level. Canonical ``SignalWeightsStorage``
is indexed as ``(time_index, signal_uid, asset_identifier)``, so the current signal
needs to read start dates from ``index_progress[signal_uid][asset_identifier]``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd
from msm_portfolios.asset_scope import (
    asset_spot_reference_unique_identifier,
    asset_unique_identifier,
)
from msm_portfolios.contrib.signals.market_cap import AssetMistMatch, MarketCap
from msm_portfolios.data_nodes import ASSET_IDENTIFIER

from mainsequence.client.metatables import UpdateStatistics


def _min_nested_timestamp(value: Any) -> Any:
    if not isinstance(value, Mapping):
        return value

    candidates = [
        candidate
        for nested_value in value.values()
        if (candidate := _min_nested_timestamp(nested_value)) is not None
    ]
    return min(candidates) if candidates else None


def signal_asset_start_date(
    update_statistics: UpdateStatistics,
    *,
    signal_uid: str,
    asset_identifier: str,
    fallback_date: Any,
) -> Any:
    """Return the incremental start date for one signal/asset coordinate."""

    progress = update_statistics.index_progress or {}
    signal_progress = progress.get(signal_uid)
    if isinstance(signal_progress, Mapping):
        value = _min_nested_timestamp(signal_progress.get(asset_identifier))
        return value if value is not None else fallback_date

    value = _min_nested_timestamp(progress.get(asset_identifier))
    return value if value is not None else fallback_date


class BinanceMarketCapSignal(MarketCap):
    """MarketCap signal with canonical SignalWeights update-stat lookup."""

    def _signal_asset_start_date(self, asset_identifier: str) -> Any:
        fallback_date = getattr(self.update_statistics, "_initial_fallback_date", None)
        if fallback_date is None:
            fallback_date = self.get_offset_start()

        signal_uid = getattr(self, "_update_statistics_signal_uid", None) or self.signal_uid
        return signal_asset_start_date(
            self.update_statistics,
            signal_uid=signal_uid,
            asset_identifier=asset_identifier,
            fallback_date=fallback_date,
        )

    def _calculate_signal_weights(self) -> pd.DataFrame:
        asset_list = self.get_update_asset_list() or []
        if len(asset_list) < self.min_number_of_assets:
            raise AssetMistMatch(
                f"only {len(asset_list)} in asset_list minum are {self.min_number_of_assets} "
            )

        unique_identifier_range_market_cap_map = {
            asset_unique_identifier(asset): {
                "start_date": self._signal_asset_start_date(asset_unique_identifier(asset)),
                "start_date_operand": ">",
            }
            for asset in asset_list
        }

        market_cap_uid_range_map = {
            asset_spot_reference_unique_identifier(asset): unique_identifier_range_market_cap_map[
                asset_unique_identifier(asset)
            ]
            for asset in asset_list
        }

        market_cap_uid_to_asset_uid = {
            asset_spot_reference_unique_identifier(asset): asset_unique_identifier(asset)
            for asset in asset_list
        }

        mc = self.historical_market_cap_ts.get_df_between_dates(
            dimension_range_map=[
                {"coordinate": {ASSET_IDENTIFIER: uid}, **date_info}
                for uid, date_info in market_cap_uid_range_map.items()
            ],
            great_or_equal=False,
        )
        mc = mc[~mc.index.duplicated(keep="first")]

        if mc.shape[0] == 0:
            self.logger.info("No data in Market Cap historical market cap")
            return pd.DataFrame(columns=["time_index", ASSET_IDENTIFIER, "signal_weight"])

        mc = mc.reset_index(ASSET_IDENTIFIER)
        mc[ASSET_IDENTIFIER] = mc[ASSET_IDENTIFIER].map(market_cap_uid_to_asset_uid)
        mc = mc.set_index(ASSET_IDENTIFIER, append=True)

        unique_in_mc = mc.index.get_level_values(ASSET_IDENTIFIER).unique().shape[0]
        if unique_in_mc != len(asset_list):
            self.logger.warning(
                "Market Cap and asset_list does not match missing assets will be set to 0"
            )

        if mc.shape[0] == 0:
            return pd.DataFrame(columns=["time_index", ASSET_IDENTIFIER, "signal_weight"])

        mc_raw = mc.pivot_table(columns=ASSET_IDENTIFIER, index="time_index")
        mc_raw = mc_raw.ffill().bfill()

        dollar_volume_df = mc_raw["volume"] * mc_raw["price"]

        atvr_dict = {}
        for window in self.rolling_atvr_volume_windows:
            rolling_median = dollar_volume_df.rolling(window=window, min_periods=1).median()
            annualized_traded_value = rolling_median * 252
            annualized_traded_value = annualized_traded_value.reindex(mc_raw.index).ffill().bfill()
            atvr_dict[window] = annualized_traded_value.div(mc_raw["market_cap"])

        atvr_masks = [
            atvr_dict[window] >= self.minimum_atvr_ratio
            for window in self.rolling_atvr_volume_windows
        ]
        combined_atvr_mask = pd.DataFrame(
            np.logical_and.reduce([mask.values for mask in atvr_masks]),
            index=mc_raw.index,
            columns=mc_raw.volume.columns,
        )

        freq_window = max(self.rolling_atvr_volume_windows)
        trading_flag = dollar_volume_df.fillna(0) > 0
        trading_frequency = trading_flag.rolling(window=freq_window, min_periods=1).mean()
        frequency_mask = trading_frequency >= self.frequency_trading_percent
        liquidity_mask = combined_atvr_mask & frequency_mask

        assets_excluded = mc_raw["market_cap"].rank(axis=1, ascending=False) > self.num_top_assets

        filtered_mc = mc_raw["market_cap"].copy()
        filtered_mc[assets_excluded] = 0
        filtered_mc[~liquidity_mask] = 0

        weights = filtered_mc.div(filtered_mc.sum(axis=1), axis=0)
        weights = weights.fillna(0)

        if self.volatility_control_configuration is not None:
            log_returns = (np.log(mc_raw["price"])).diff()

            ewm_vol = (log_returns * weights).sum(axis=1).ewm(
                span=self.volatility_control_configuration.ewm_span, adjust=False
            ).std() * np.sqrt(self.volatility_control_configuration.ann_factor)

            scaling_factor = self.volatility_control_configuration.target_volatility / ewm_vol
            scaling_factor = scaling_factor.clip(upper=1.0)
            weights = weights.mul(scaling_factor, axis=0)

        return weights.stack().rename("signal_weight").to_frame()


__all__ = ["BinanceMarketCapSignal", "signal_asset_start_date"]
