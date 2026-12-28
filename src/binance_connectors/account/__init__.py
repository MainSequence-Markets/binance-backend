"""Family, verified Binance UID and environment identify a registration across key rotations.
The API key fingerprint is for auditing. Managed credentials are stored in encrypted columns.
"""

from __future__ import annotations

import hashlib

from binance_connectors.settings import BINANCE_VENUE

# Account environments.
BINANCE_LIVE_ENVIRONMENT = "live"
BINANCE_PAPER_ENVIRONMENT = "paper"
BINANCE_ENVIRONMENTS = (BINANCE_LIVE_ENVIRONMENT, BINANCE_PAPER_ENVIRONMENT)

# unique_identifier suffixes (mirrors the project's ``<token>__VENUE`` asset convention).
BINANCE_LIVE_UID_SUFFIX = f"__{BINANCE_VENUE}"
BINANCE_PAPER_UID_SUFFIX = f"__{BINANCE_VENUE}_PAPER"

# Length of the API-key fingerprint stored for audit.
_API_KEY_FINGERPRINT_LENGTH = 16


def environment_for_is_paper(is_paper: bool) -> str:
    """Return the environment label for a paper/live flag."""
    return BINANCE_PAPER_ENVIRONMENT if is_paper else BINANCE_LIVE_ENVIRONMENT


def account_uid_suffix(is_paper: bool) -> str:
    """Return the unique_identifier suffix for a paper/live flag."""
    return BINANCE_PAPER_UID_SUFFIX if is_paper else BINANCE_LIVE_UID_SUFFIX


def api_key_fingerprint(api_key: str) -> str:
    """Return a stable, non-reversible fingerprint of a Binance API key.

    Hashes the public API **key** (never the secret), so the same key always resolves to the same
    audit fingerprint without storing or leaking the key itself.
    """
    cleaned = (api_key or "").strip()
    if not cleaned:
        raise ValueError("api_key must be a non-empty string.")
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:_API_KEY_FINGERPRINT_LENGTH]


def build_account_unique_identifier(*, account_number: str, is_paper: bool) -> str:
    """Build the stable ``Account.unique_identifier`` for a Binance account.

    The verified account number includes the family. The suffix distinguishes paper and live.
    """
    cleaned = (account_number or "").strip()
    if not cleaned:
        raise ValueError("account_number must be a non-empty string.")
    return f"{cleaned}{account_uid_suffix(is_paper)}"


__all__ = [
    "BINANCE_ENVIRONMENTS",
    "BINANCE_LIVE_ENVIRONMENT",
    "BINANCE_PAPER_ENVIRONMENT",
    "account_uid_suffix",
    "api_key_fingerprint",
    "build_account_unique_identifier",
    "environment_for_is_paper",
]
