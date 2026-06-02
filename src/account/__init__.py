"""Binance account registration and holdings for ms-markets (ADR 0007).

This package mirrors the asset pattern for Binance accounts:

- one-to-one ``AccountTable`` detail MetaTables (``BinanceSpotAccountDetails`` /
  ``BinanceFuturesAccountDetail``) — added in T2
- authenticated Binance services + ``register_binance_account`` — added in T4/T5
- the ``account register`` CLI endpoint — added in T6

T1 (this module) provides the package skeleton: the account-family constants and the stable
``unique_identifier`` scheme used as the ``Account`` upsert key. The registration contract (ADR 0007)
always (1) gets-or-creates the ``Account`` keyed on this ``unique_identifier`` and (2) snapshots
holdings.
"""

from __future__ import annotations

import hashlib

from ..settings import (
    BINANCE_FUTURES_UID_SUFFIX,
    BINANCE_FUTURES_VENUE,
    BINANCE_UID_SUFFIX,
    BINANCE_VENUE,
)

# Account families. Values match the asset-side family literals
# (``binance_asset_characteristics``) so spot/usdm naming stays consistent across the project.
BINANCE_SPOT_ACCOUNT_FAMILY = "spot"
BINANCE_USDM_FUTURES_ACCOUNT_FAMILY = "usdm_futures"

BINANCE_ACCOUNT_FAMILIES = (
    BINANCE_SPOT_ACCOUNT_FAMILY,
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY,
)

# Per-family venue + unique_identifier suffix, reusing the project's existing asset venue/suffix
# constants so account identities follow the same ``<token>__BINANCE`` / ``__BINANCE_FUTURES``
# convention as assets.
_ACCOUNT_FAMILY_VENUE = {
    BINANCE_SPOT_ACCOUNT_FAMILY: BINANCE_VENUE,
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY: BINANCE_FUTURES_VENUE,
}
_ACCOUNT_FAMILY_UID_SUFFIX = {
    BINANCE_SPOT_ACCOUNT_FAMILY: BINANCE_UID_SUFFIX,
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY: BINANCE_FUTURES_UID_SUFFIX,
}

# Length of the API-key fingerprint embedded in the account unique_identifier.
_API_KEY_FINGERPRINT_LENGTH = 16


def normalize_account_family(account_family: str) -> str:
    """Return a supported account family, raising ``ValueError`` for anything else."""

    normalized = account_family.strip().lower()
    if normalized not in BINANCE_ACCOUNT_FAMILIES:
        raise ValueError(
            f"Unsupported Binance account family {account_family!r}. Supported families are "
            f"{', '.join(BINANCE_ACCOUNT_FAMILIES)}."
        )
    return normalized


def account_family_venue(account_family: str) -> str:
    """Return the venue string for a Binance account family."""

    return _ACCOUNT_FAMILY_VENUE[normalize_account_family(account_family)]


def api_key_fingerprint(api_key: str) -> str:
    """Return a stable, non-reversible fingerprint of a Binance API key.

    Hashes the public API **key** (never the secret), so the same key always resolves to the same
    account identity without storing or leaking the key itself.
    """

    cleaned = api_key.strip()
    if not cleaned:
        raise ValueError("api_key must be a non-empty string.")
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:_API_KEY_FINGERPRINT_LENGTH]


def build_account_unique_identifier(*, account_family: str, api_key: str) -> str:
    """Build the stable ``Account.unique_identifier`` for a Binance account.

    Identity is ``<api-key-fingerprint><family-suffix>`` — e.g. ``ab12cd34ef56ab78__BINANCE`` for a
    spot account — mirroring the project's ``<token>__BINANCE``/``__BINANCE_FUTURES`` asset
    convention. It is the upsert key for ``msm.api.accounts.Account``, so it must be stable per API
    key and per family.
    """

    family = normalize_account_family(account_family)
    suffix = _ACCOUNT_FAMILY_UID_SUFFIX[family]
    return f"{api_key_fingerprint(api_key)}{suffix}"


__all__ = [
    "BINANCE_ACCOUNT_FAMILIES",
    "BINANCE_SPOT_ACCOUNT_FAMILY",
    "BINANCE_USDM_FUTURES_ACCOUNT_FAMILY",
    "account_family_venue",
    "api_key_fingerprint",
    "build_account_unique_identifier",
    "normalize_account_family",
]
