"""Canonical execution marks for Binance USD-M portfolio accounting."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from typing import Annotated, Any, ClassVar

import pandas as pd
from msm.settings import ASSET_IDENTIFIER_DIMENSION
from msm.time_index.assets import AssetIndexedUpdaterConfiguration, AssetTimestampedUpdater
from pydantic import ConfigDict, Field, WithJsonSchema, field_validator
from sqlalchemy import DateTime, Float, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from binance_connectors.base import ProjectBase
from binance_connectors.market_data.storage import _ASSET_IDENTIFIER_FK
from binance_connectors.metatables import (
    BinanceMarketsTimeIndexMetaTableMixin,
    ProjectStorageNameMixin,
)
from metatables import TimeIndexTableRef, TimeIndexTableUpdater


class BinancePortfolioMarkStorage(
    ProjectStorageNameMixin,
    BinanceMarketsTimeIndexMetaTableMixin,
    ProjectBase,
):
    """Normalized, revisioned daily marks consumed by PortfolioEngine."""

    __project_storage_concept__: ClassVar[str] = "usdm_mark"
    __markets_base_identifier__: ClassVar[str] = "BinanceUsdmMarkTS"
    __metatable_description__ = (
        "Canonical revisioned Binance portfolio marks keyed by registered Asset. "
        "The quote Asset and source revision make execution and accounting replayable."
    )
    __cadence__: ClassVar[str] = "1d"
    __time_index_name__: ClassVar[str] = "time_index"
    __index_names__: ClassVar[list[str]] = ["time_index", ASSET_IDENTIFIER_DIMENSION]

    time_index: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={
            "label": "Mark Time",
            "description": "UTC economic timestamp of the canonical portfolio mark.",
        },
    )
    asset_identifier: Mapped[str] = mapped_column(
        String(255),
        ForeignKey(_ASSET_IDENTIFIER_FK, ondelete="RESTRICT"),
        nullable=False,
        info={
            "label": "Marked Asset",
            "description": "Canonical registered Binance instrument identifier.",
        },
    )
    observed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={
            "label": "Observed At",
            "description": "UTC as-known availability timestamp of this mark revision.",
        },
    )
    price: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        info={
            "label": "Price",
            "description": "Finite strictly positive execution and accounting mark.",
        },
    )
    price_asset_identifier: Mapped[str] = mapped_column(
        String(255),
        ForeignKey(_ASSET_IDENTIFIER_FK, ondelete="RESTRICT"),
        nullable=False,
        info={
            "label": "Price Asset",
            "description": "Canonical Asset in which price is denominated.",
        },
    )
    source_revision: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        info={
            "label": "Source Revision",
            "description": "SHA-256 revision of the normalized source observation.",
        },
    )


PortfolioPriceDependency = TimeIndexTableUpdater | TimeIndexTableRef


class BinancePortfolioMarkConfig(AssetIndexedUpdaterConfiguration):
    """Hash-bearing source, scope, quote, and value-column identity."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    source_price_instance: Annotated[
        PortfolioPriceDependency,
        Field(description="Canonical interpolated Binance price dependency."),
        WithJsonSchema({"type": "object"}),
    ]
    price_asset_identifier: str = Field(min_length=1)
    price_column: str = Field(default="close", min_length=1)

    @field_validator("asset_list")
    @classmethod
    def require_asset_scope(cls, value: Any) -> Any:
        if value is None or not list(value):
            raise ValueError("Binance portfolio marks require an explicit asset_list.")
        return value


def portfolio_mark_source_revision(
    *,
    source_identifier: str,
    time_index: Any,
    asset_identifier: str,
    price_column: str,
    price: float,
    observed_at: Any,
) -> str:
    """Return the stable revision of one normalized economic mark."""

    payload = {
        "schema": "binance-portfolio-mark/v1",
        "source_identifier": str(source_identifier),
        "time_index": pd.Timestamp(time_index).isoformat(),
        "asset_identifier": str(asset_identifier),
        "price_column": str(price_column),
        "price": format(float(price), ".17g"),
        "observed_at": pd.Timestamp(observed_at).isoformat(),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class BinancePortfolioMarks(AssetTimestampedUpdater):
    """Normalize interpolated prices into the strict accounting mark contract."""

    def __init__(
        self, config: BinancePortfolioMarkConfig, *, hash_namespace: str | None = None
    ) -> None:
        self.mark_config = config
        super().__init__(
            config=config,
            output_table=BinancePortfolioMarkStorage,
            hash_namespace=hash_namespace,
        )

    @classmethod
    def _required_output_table(cls) -> type[BinancePortfolioMarkStorage]:
        return BinancePortfolioMarkStorage

    def dependencies(self) -> dict[str, PortfolioPriceDependency]:
        return {"source_prices": self.mark_config.source_price_instance}

    def get_asset_list(self) -> list[Any]:
        return list(self.mark_config.asset_list or ())

    def update(self) -> pd.DataFrame:
        source = self.mark_config.source_price_instance.get_df_between_dates(
            dimension_range_map=self.get_asset_dimension_range_map_great_or_equal(),
        )
        if source is None or source.empty:
            return pd.DataFrame()
        flat = source.copy().reset_index()
        if "interpolated" in flat:
            # A carried-forward price is not a mark: a Future trades at its next observed price.
            flat = flat[~flat["interpolated"].astype("boolean").fillna(False).astype(bool)]
            if flat.empty:
                return pd.DataFrame()
        required = {"time_index", ASSET_IDENTIFIER_DIMENSION, self.mark_config.price_column}
        missing = sorted(required - set(flat.columns))
        if missing:
            raise ValueError("Portfolio mark source is missing columns: " + ", ".join(missing))
        flat["time_index"] = pd.to_datetime(flat["time_index"], utc=True).astype(
            "datetime64[ns, UTC]"
        )
        if "observed_at" in flat:
            flat["observed_at"] = pd.to_datetime(flat["observed_at"], utc=True).astype(
                "datetime64[ns, UTC]"
            )
        else:
            flat["observed_at"] = flat["time_index"]
        flat["price"] = pd.to_numeric(flat[self.mark_config.price_column], errors="raise").astype(
            "float64"
        )
        if not flat["price"].map(math.isfinite).all() or (flat["price"] <= 0).any():
            raise ValueError("Portfolio marks must be finite and strictly positive.")
        flat[ASSET_IDENTIFIER_DIMENSION] = flat[ASSET_IDENTIFIER_DIMENSION].astype(str)
        expected = set(self.asset_unique_identifiers(self.get_asset_list()) or ())
        unexpected = sorted(set(flat[ASSET_IDENTIFIER_DIMENSION]) - expected)
        if unexpected:
            raise ValueError(
                "Portfolio mark source returned out-of-scope Assets: " + ", ".join(unexpected)
            )
        flat["price_asset_identifier"] = self.mark_config.price_asset_identifier
        source_identifier = getattr(
            getattr(self.mark_config.source_price_instance, "output_metadata", None), "uid", None
        ) or getattr(
            getattr(self.mark_config.source_price_instance, "output_table", None),
            "__metatable_identifier__",
            self.mark_config.source_price_instance.__class__.__name__,
        )
        flat["source_revision"] = [
            portfolio_mark_source_revision(
                source_identifier=str(source_identifier),
                time_index=row.time_index,
                asset_identifier=getattr(row, ASSET_IDENTIFIER_DIMENSION),
                price_column=self.mark_config.price_column,
                price=row.price,
                observed_at=row.observed_at,
            )
            for row in flat.itertuples(index=False)
        ]
        result = flat[
            [
                "time_index",
                ASSET_IDENTIFIER_DIMENSION,
                "observed_at",
                "price",
                "price_asset_identifier",
                "source_revision",
            ]
        ]
        if result.duplicated(subset=["time_index", ASSET_IDENTIFIER_DIMENSION]).any():
            raise ValueError("Portfolio mark source contains duplicate coordinates.")
        result = result.set_index(["time_index", ASSET_IDENTIFIER_DIMENSION]).sort_index()
        return self.update_statistics.filter_df_by_latest_value(result)


__all__ = [
    "BinancePortfolioMarkConfig",
    "BinancePortfolioMarkStorage",
    "BinancePortfolioMarks",
    "portfolio_mark_source_revision",
]
