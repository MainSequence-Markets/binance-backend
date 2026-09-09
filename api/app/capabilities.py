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
            purpose="Register Binance accounts from Main Sequence Secret references.",
            contents=["account registrations", "credential references"],
            actions=["register", "refresh", "deactivate"],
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
            key="portfolios",
            name="Market-cap portfolios",
            purpose="Build Binance market-cap portfolios with shared price graph dependencies.",
            contents=["market-cap signal", "interpolated valuation prices", "portfolio values"],
            actions=["build portfolio"],
            surfaces=["cli"],
            availability="partial",
        ),
    ]
