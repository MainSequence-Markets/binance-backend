from __future__ import annotations

STABLE_COINS_SYMBOLS: frozenset[str] = frozenset(
    {
        "USDT",
        "USDC",
        "USDS",
        "USD1",
        "USDE",
        "FDUSD",
        "BUSD",
        "TUSD",
        "USDP",
        "PYUSD",
        "DAI",
        "USDD",
        "SUSDE",
        "USD0",
        "USD0++",
        "USDX",
        "GUSD",
        "LUSD",
        "FRAX",
        "SUSD",
        "MIM",
        "CRVUSD",
        "EURS",
        "EURC",
        "EURI",
        "AEUR",
    }
)
STABLECOIN_SYMBOLS = STABLE_COINS_SYMBOLS


def is_stablecoin_symbol(symbol: str) -> bool:
    return symbol.strip().upper() in STABLE_COINS_SYMBOLS


__all__ = ["STABLE_COINS_SYMBOLS", "STABLECOIN_SYMBOLS", "is_stablecoin_symbol"]
