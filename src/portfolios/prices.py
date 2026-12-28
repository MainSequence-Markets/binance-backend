"""The interpolated Binance prices that value a portfolio of this connector.

The interpolated-price table is keyed by Binance instrument (``BTC/USDT__BINANCE``), and a spot
portfolio holds currencies (``BTC__BINANCE``). ``BinanceHeldAssetPrices`` is the interpolation node
a spot portfolio is valued from: it writes the instruments' prices, and answers a read of a held
Asset with the prices of the instrument that values it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd
from msm.settings import ASSET_IDENTIFIER_DIMENSION
from msm_portfolios.contrib.prices.updaters import InterpolatedPrices, InterpolatedPricesConfig
from pydantic import Field, model_validator

from .series_instances import (
    INTERPOLATION_RULE,
    INTERPOLATION_UPSAMPLE_FREQUENCY,
    interpolated_prices_storage,
)


class BinanceHeldAssetPricesConfig(InterpolatedPricesConfig):
    """The interpolation, and the instrument whose price values each held Asset."""

    price_asset_by_held_asset: dict[str, str] = Field(
        min_length=1,
        description="Held Asset identifier to the Binance instrument whose price values it.",
    )
    quote_asset_identifier: str = Field(
        min_length=1,
        description="The Asset every price is quoted in; held itself, it is worth 1.0.",
    )

    @model_validator(mode="after")
    def _one_instrument_per_held_asset(self) -> BinanceHeldAssetPricesConfig:
        instruments = list(self.price_asset_by_held_asset.values())
        if len(set(instruments)) != len(instruments):
            raise ValueError("One instrument cannot value two held Assets.")
        if self.quote_asset_identifier in self.price_asset_by_held_asset:
            raise ValueError("The quote Asset is worth 1.0 and takes no instrument.")
        return self


class BinanceHeldAssetPrices(InterpolatedPrices):
    """Interpolated instrument prices, read by the Assets a portfolio holds.

    The table holds instruments and no held Asset, so portfolios with another quote Asset or
    another price column share it. The node reads its own progress by instrument with
    ``dimension_range_map``, and those reads are answered as they are stored.
    """

    @property
    def _price_asset_by_held_asset(self) -> dict[str, str]:
        return self.interpolation_config.price_asset_by_held_asset

    @property
    def _quote_asset_identifier(self) -> str:
        return self.interpolation_config.quote_asset_identifier

    def get_df_between_dates(self, *args: Any, **kwargs: Any) -> pd.DataFrame:
        if kwargs.get("dimension_range_map") is not None:
            return super().get_df_between_dates(*args, **kwargs)
        filters = dict(kwargs.pop("dimension_filters", None) or {})
        requested = filters.get(ASSET_IDENTIFIER_DIMENSION)
        held = self._held_assets(requested)
        filters[ASSET_IDENTIFIER_DIMENSION] = self._instruments(held)
        frame = super().get_df_between_dates(*args, dimension_filters=filters, **kwargs)
        return self._held_asset_frame(frame, held)

    def get_last_observation(
        self,
        *,
        dimension_filters: Mapping[str, Sequence[Any]] | None = None,
        dimension_range_map: Sequence[Mapping[str, Any]] | None = None,
        **kwargs: Any,
    ) -> pd.DataFrame:
        filters = dict(dimension_filters or {})
        ranges = [dict(entry) for entry in dimension_range_map or ()]
        requested = [
            entry["coordinate"][ASSET_IDENTIFIER_DIMENSION]
            for entry in ranges
            if ASSET_IDENTIFIER_DIMENSION in entry.get("coordinate", {})
        ] or filters.get(ASSET_IDENTIFIER_DIMENSION)
        held = self._held_assets(requested)
        filters[ASSET_IDENTIFIER_DIMENSION] = self._instruments(held)
        if ranges:
            ranges = self._instrument_ranges(ranges)
        frame = super().get_last_observation(
            dimension_filters=filters, dimension_range_map=ranges or None, **kwargs
        )
        mapped = self._held_asset_frame(frame, held)
        if mapped.empty or self._quote_asset_identifier not in held:
            return mapped
        # The quote Asset has a row at every instrument's last price; its own last is the newest.
        assets = mapped.index.get_level_values(ASSET_IDENTIFIER_DIMENSION)
        times = mapped.index.get_level_values("time_index")
        quote = assets == self._quote_asset_identifier
        return mapped[~quote | (times == times[quote].max())]

    def _held_assets(self, requested: Sequence[Any] | None) -> list[str]:
        known = [*self._price_asset_by_held_asset, self._quote_asset_identifier]
        if requested is None:
            return known
        held = list(dict.fromkeys(str(asset) for asset in requested))
        unknown = sorted(set(held) - set(known))
        if unknown:
            raise ValueError("No Binance instrument values: " + ", ".join(unknown))
        return held

    def _instruments(self, held: Sequence[str]) -> list[str]:
        """The instruments to read; every one when the quote Asset is read.

        The quote Asset has no price row: it is worth 1.0 whenever any instrument has a price, so
        its times do not depend on which other Assets a read names.
        """

        if self._quote_asset_identifier in held:
            return list(self._price_asset_by_held_asset.values())
        return [self._price_asset_by_held_asset[asset] for asset in held]

    def _instrument_ranges(self, ranges: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Each held Asset's range on its instrument; the quote Asset's range on every one."""

        by_instrument: dict[str, dict[str, Any]] = {}
        for entry in ranges:
            asset = str(entry["coordinate"][ASSET_IDENTIFIER_DIMENSION])
            instruments = (
                self._price_asset_by_held_asset.values()
                if asset == self._quote_asset_identifier
                else [self._price_asset_by_held_asset[asset]]
            )
            for instrument in instruments:
                translated = {
                    **entry,
                    "coordinate": {**entry["coordinate"], ASSET_IDENTIFIER_DIMENSION: instrument},
                }
                known = by_instrument.setdefault(instrument, translated)
                if known != translated:
                    raise ValueError(
                        "The quote Asset and a held Asset were read with different bounds; "
                        "read them separately."
                    )
        return list(by_instrument.values())

    def _held_asset_frame(self, frame: pd.DataFrame | None, held: Sequence[str]) -> pd.DataFrame:
        if frame is None or frame.empty:
            return pd.DataFrame()
        index_names = list(frame.index.names)
        flat = frame.reset_index()
        held_by_instrument = {
            instrument: asset for asset, instrument in self._price_asset_by_held_asset.items()
        }
        flat[ASSET_IDENTIFIER_DIMENSION] = (
            flat[ASSET_IDENTIFIER_DIMENSION].astype(str).map(held_by_instrument)
        )
        if self._quote_asset_identifier in held:
            quote = flat.drop_duplicates(subset=["time_index"]).copy()
            quote[ASSET_IDENTIFIER_DIMENSION] = self._quote_asset_identifier
            for column in quote.columns.difference(index_names):
                if pd.api.types.is_float_dtype(quote[column]):
                    quote[column] = 1.0
            flat = pd.concat([flat, quote], ignore_index=True)
        flat = flat[flat[ASSET_IDENTIFIER_DIMENSION].isin(set(held))]
        return flat.set_index(index_names).sort_index()


def _bars_table_name(source: Any) -> str:
    metadata = getattr(source, "output_metadata", None) or getattr(source, "output_table", None)
    return str(metadata.physical_table_name)


def build_interpolated_prices(
    *, source: Any, asset_identifiers: Sequence[str], hash_namespace: str | None = None
) -> InterpolatedPrices:
    """The interpolated prices of ``asset_identifiers``, read by instrument."""

    return InterpolatedPrices(
        interpolation_config=InterpolatedPricesConfig(
            asset_list=list(asset_identifiers),
            source_price_instance=source,
            upsample_frequency_id=INTERPOLATION_UPSAMPLE_FREQUENCY,
            intraday_bar_interpolation_rule=INTERPOLATION_RULE,
        ),
        output_table=interpolated_prices_storage(_bars_table_name(source)),
        hash_namespace=hash_namespace,
    )


def build_held_asset_prices(
    *,
    source: Any,
    price_asset_by_held_asset: Mapping[str, str],
    quote_asset_identifier: str,
    hash_namespace: str | None = None,
) -> BinanceHeldAssetPrices:
    """The interpolated prices of the instruments, read by the Assets they value."""

    return BinanceHeldAssetPrices(
        interpolation_config=BinanceHeldAssetPricesConfig(
            asset_list=list(price_asset_by_held_asset.values()),
            source_price_instance=source,
            upsample_frequency_id=INTERPOLATION_UPSAMPLE_FREQUENCY,
            intraday_bar_interpolation_rule=INTERPOLATION_RULE,
            price_asset_by_held_asset=dict(price_asset_by_held_asset),
            quote_asset_identifier=str(quote_asset_identifier),
        ),
        output_table=interpolated_prices_storage(_bars_table_name(source)),
        hash_namespace=hash_namespace,
    )


__all__ = [
    "BinanceHeldAssetPrices",
    "BinanceHeldAssetPricesConfig",
    "build_held_asset_prices",
    "build_interpolated_prices",
]
