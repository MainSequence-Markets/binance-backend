"""Observed current market cap keyed by registered Binance base currencies."""

from __future__ import annotations

import datetime as dt
import math
import uuid

import pandas as pd
from msm.data_nodes.assets import AssetTimestampedDataNode
from msm.settings import ASSET_IDENTIFIER_DIMENSION
from pydantic import Field

from mainsequence.meta_tables import BaseConfiguration
from src.market_cap_storage import BaseCurrencyMarketCapStorage


class BaseCurrencyMarketCapConfig(BaseConfiguration):
    """The Universe UID is the complete persisted updater identity."""

    universe_uid: uuid.UUID = Field(description="Registered AssetUniverse UID to resolve and update.")


class CoinLoreBaseCurrencyMarketCap(AssetTimestampedDataNode):
    """Publish one CoinLore plan to the provider-neutral market-cap storage."""

    def __init__(
        self,
        config: BaseCurrencyMarketCapConfig,
        *,
        hash_namespace: str | None = None,
    ) -> None:
        # Prepared plans are transient execution input, not updater configuration. In
        # particular, MarketCapUniversePlan contains read-only MappingProxyType values
        # that must never cross the SDK deterministic constructor-hashing boundary.
        self._prepared_plan = None
        self._resolved_plan_cache = None
        super().__init__(
            config=config,
            output_table=BaseCurrencyMarketCapStorage,
            hash_namespace=hash_namespace,
        )

    def set_prepared_plan(self, plan) -> None:
        """Attach one transient plan after deterministic updater initialization."""

        if plan.universe_uid != str(self.config.universe_uid):
            raise ValueError("Prepared market-cap plan belongs to a different Asset Universe.")
        self._prepared_plan = plan

    @classmethod
    def _required_output_table(cls) -> type[BaseCurrencyMarketCapStorage]:
        return BaseCurrencyMarketCapStorage

    def _resolve_plan(self):
        from src.assets.msm_asset_registry import query_msm_assets_by_unique_identifier
        from src.assets.msm_runtime import create_universe_markets_runtime
        from src.universes.materialized import list_asset_universe_assets
        from src.universes.services import plan_asset_universe

        cached = getattr(self, "_resolved_plan_cache", None)
        if cached is not None:
            return cached
        plan = self._prepared_plan or plan_asset_universe(self.config.universe_uid)
        if plan.blockers:
            raise ValueError("Market-cap plan is blocked: " + " ".join(plan.blockers))
        if plan.universe_uid != str(self.config.universe_uid):
            raise ValueError("Prepared market-cap plan belongs to a different Asset Universe.")
        identifiers = list(plan.asset_identifiers_by_symbol.values())
        create_universe_markets_runtime()
        registered = query_msm_assets_by_unique_identifier(identifiers)
        missing = sorted(set(identifiers) - set(registered))
        wrong_types = sorted(
            identifier
            for identifier, asset in registered.items()
            if getattr(asset, "asset_type", None) != "currency"
        )
        if missing or wrong_types:
            details = []
            if missing:
                details.append("missing: " + ", ".join(missing))
            if wrong_types:
                details.append("not currency: " + ", ".join(wrong_types))
            raise ValueError(
                "Market-cap storage only accepts registered currency assets ("
                + "; ".join(details)
                + ")."
            )
        if self._prepared_plan is None:
            current = {
                row["unique_identifier"]: row for row in list_asset_universe_assets(plan.universe_uid)
            }
            expected = set(plan.asset_identifiers_by_symbol.values())
            if set(current) != expected:
                raise ValueError(
                    "Asset Universe membership does not match the current source plan; "
                    "run the canonical Universe execution first."
                )
            wrong = sorted(
                identifier for identifier, row in current.items() if row["asset_type"] != "currency"
            )
            if wrong:
                raise ValueError(
                    "Market-cap storage only accepts currency assets: " + ", ".join(wrong) + "."
                )
        self._resolved_plan_cache = plan
        return plan

    def get_asset_list(self) -> list[str]:
        plan = self._resolve_plan()
        return [plan.asset_identifiers_by_symbol[record.symbol] for record in plan.selected_records]

    def update(self) -> pd.DataFrame:
        plan = self._resolve_plan()
        try:
            rows = []
            timestamp = pd.Timestamp(plan.observed_at)
            timestamp = (
                timestamp.tz_localize("UTC")
                if timestamp.tz is None
                else timestamp.tz_convert("UTC")
            )
            for record in plan.selected_records:
                market_cap = float(record.market_cap)
                if not math.isfinite(market_cap) or market_cap < 0:
                    raise ValueError(f"Invalid market cap for {record.symbol}.")
                rows.append(
                    {
                        "time_index": timestamp,
                        ASSET_IDENTIFIER_DIMENSION: plan.asset_identifiers_by_symbol[record.symbol],
                        "market_cap": market_cap,
                        "price": math.nan,
                        "volume": math.nan,
                    }
                )
            frame = pd.DataFrame(rows)
            if frame.empty:
                return frame
            frame["time_index"] = pd.to_datetime(frame["time_index"], utc=True).astype(
                "datetime64[ns, UTC]"
            )
            return frame.set_index(["time_index", ASSET_IDENTIFIER_DIMENSION]).sort_index()
        finally:
            # One immutable plan belongs to one update cycle. A later run must observe again.
            self._resolved_plan_cache = None
            self._prepared_plan = None


def run_base_currency_market_cap_datanode(
    universe_uid: uuid.UUID | str, *, hash_namespace: str | None = None
):
    from src.assets.msm_runtime import create_universe_markets_runtime

    create_universe_markets_runtime(models=[BaseCurrencyMarketCapStorage])
    node = CoinLoreBaseCurrencyMarketCap(
        config=BaseCurrencyMarketCapConfig(universe_uid=uuid.UUID(str(universe_uid))),
        hash_namespace=hash_namespace,
    )
    return node.run()


__all__ = [
    "BaseCurrencyMarketCapConfig",
    "BaseCurrencyMarketCapStorage",
    "CoinLoreBaseCurrencyMarketCap",
    "run_base_currency_market_cap_datanode",
]
