from __future__ import annotations

from .schemas import CapabilitySummary


def capability_summaries() -> list[CapabilitySummary]:
    return [
        CapabilitySummary(
            key="assets",
            name="Binance assets",
            purpose="Discover and register Binance spot, futures, delivery, COIN-M, and option assets.",
            contents=["registered assets", "provider details", "registration plans"],
            actions=["plan registration", "execute registration"],
            surfaces=["api", "cli"],
            availability="available",
        ),
        CapabilitySummary(
            key="accounts",
            name="Binance accounts",
            purpose="Register Binance accounts with their API keys, stored encrypted (ADR 0021).",
            contents=["account registrations", "encrypted API keys"],
            actions=["register", "refresh", "sync", "remove (deletes the stored keys)"],
            surfaces=["api", "cli"],
            availability="available",
        ),
        CapabilitySummary(
            key="holdings",
            name="Account holdings",
            purpose="Capture and inspect immutable ms-markets account holdings snapshots.",
            contents=["holdings sets", "positions"],
            actions=["capture holdings"],
            surfaces=["api", "cli"],
            availability="available",
        ),
        CapabilitySummary(
            key="universes",
            name="Market-cap Universes",
            purpose="Configure, preview, and materialize ranked Binance base-currency universes.",
            contents=["universe sources", "asset universes", "base-currency memberships"],
            actions=["preview", "run", "lock", "unlock", "remove"],
            surfaces=["api", "cli"],
            availability="available",
        ),
        CapabilitySummary(
            key="market-data",
            name="Binance bars",
            purpose=(
                "Manage reusable Binance bars profiles that resolve shared datasets "
                "without exposing TimeIndexMetaTable identifiers."
            ),
            contents=["bar configurations", "resolved shared bars dataset"],
            actions=["create", "inspect", "resolve", "enable", "disable"],
            surfaces=["api", "cli"],
            availability="available",
        ),
        CapabilitySummary(
            key="market-cap-observations",
            name="Base-currency market cap",
            purpose="Publish current USD market-cap observations for Universe currency assets.",
            contents=["BinanceMarketCapTS"],
            actions=["update from Universe"],
            surfaces=["api", "cli"],
            availability="available",
        ),
        CapabilitySummary(
            key="portfolios",
            name="Market-cap portfolios",
            purpose=(
                "Build spot-currency portfolios and preflight Binance USD-M perpetual "
                "exposure with mandatory modeled funding."
            ),
            contents=[
                "market-cap source signal",
                "Future exposure mapping",
                "BinancePerpetualFundingRateTS",
                "position-accounting preflight",
            ],
            actions=["build spot portfolio", "preflight USD-M perpetual portfolio"],
            surfaces=["api", "cli"],
            availability="partial",
        ),
    ]
