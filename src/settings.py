"""Shared project settings for Binance connector modules."""

from __future__ import annotations

from functools import lru_cache

# Canonical project namespace. Used for the SDK MetaTable migration provider namespace and to derive
# stable project-owned MetaTable identifiers (e.g. the Alembic version table). Single source of truth
# — do not hardcode "binance-connectors"/"binance_connectors" elsewhere.
PROJECT_NAMESPACE = "binance-connectors"
PROJECT_NAMESPACE_SLUG = PROJECT_NAMESPACE.replace("-", "_")

# Physical table "app" segment for project-owned MetaTables. ms-markets names every table
# ``ms_markets__<identifier>__<namespace>`` (msm.base.MARKETS_TABLE_APP is hard-coded); project-owned
# tables use this project app instead so they are clearly owned by this project rather than the shared
# ms-markets app. See src/metatables.py (data tables) and src/migrations (Alembic version table).
PROJECT_TABLE_APP = PROJECT_NAMESPACE_SLUG

BINANCE_SPOT_EXCHANGE_INFO_URL = (
    "https://api.binance.com/api/v3/exchangeInfo?permissions=%5B%22SPOT%22%5D"
)
BINANCE_SPOT_API_ROOT_URL = "https://api.binance.com"
BINANCE_WEBSITE_PRODUCTS_URL = (
    "https://www.binance.com/bapi/asset/v2/public/asset-service/product/get-products?includeEtf=true"
)
BINANCE_VISION_BASE_URL = "https://data.binance.vision"
BINANCE_VISION_SPOT_DATA_PATH = "data/spot"
BINANCE_VENUE = "BINANCE"
BINANCE_EXCHANGE_CODE = "BINANCE"
BINANCE_MARKET_TYPE = "SPOT"
BINANCE_UID_SUFFIX = "__BINANCE"

BINANCE_USDM_FUTURES_EXCHANGE_INFO_URL = "https://fapi.binance.com/fapi/v1/exchangeInfo"
BINANCE_USDM_FUTURES_API_ROOT_URL = "https://fapi.binance.com"
BINANCE_VISION_USDM_DATA_PATH = "data/futures/um"
BINANCE_FUTURES_VENUE = "BINANCE_FUTURES"
BINANCE_FUTURES_MARKET_TYPE = "USDM"
BINANCE_FUTURES_UID_SUFFIX = "__BINANCE_FUTURES"
BINANCE_FUTURES_TYPE = "U_MARGINED"
PERPETUAL_CONTRACT_TYPE = "PERPETUAL"

BINANCE_OPTIONS_EXCHANGE_INFO_URL = "https://eapi.binance.com/eapi/v1/exchangeInfo"
BINANCE_OPTIONS_VENUE = "BINANCE_OPTIONS"
BINANCE_OPTIONS_MARKET_TYPE = "OPTIONS"
BINANCE_OPTIONS_UID_SUFFIX = "__BINANCE_OPTIONS"

BINANCE_COINM_FUTURES_EXCHANGE_INFO_URL = "https://dapi.binance.com/dapi/v1/exchangeInfo"
BINANCE_COINM_FUTURES_VENUE = "BINANCE_COIN_FUTURES"
BINANCE_COINM_FUTURES_MARKET_TYPE = "COINM"
BINANCE_COINM_FUTURES_UID_SUFFIX = "__BINANCE_COIN_FUTURES"
BINANCE_COINM_FUTURES_TYPE = "COIN_MARGINED"
COINM_PERPETUAL_CONTRACT_TYPE = "PERPETUAL"

# Keep these values explicit until the exact backend convention is validated
# against a logged-in MainSequence environment.
DEFAULT_CRYPTO_SECURITY_TYPE = "CRYPTO"
DEFAULT_CRYPTO_SECURITY_TYPE_2 = "CRYPTO"
DEFAULT_CRYPTO_MARKET_SECTOR = "Crypto"
DEFAULT_OPTION_SECURITY_TYPE = "OPTION"

USDM_DELIVERY_CONTRACT_TYPES = {"CURRENT_QUARTER", "NEXT_QUARTER"}
COINM_DELIVERY_CONTRACT_TYPES = {"CURRENT_QUARTER", "NEXT_QUARTER"}

BINANCE_RAW_FILE_CACHE_DIR_ENV = "BINANCE_RAW_FILE_CACHE_DIR"
BINANCE_RAW_FILE_MIRROR_ROOT_ENV = "BINANCE_RAW_FILE_MIRROR_ROOT"
BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS_ENV = "BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS"
BINANCE_RAW_FILE_TIMEOUT_SECONDS_ENV = "BINANCE_RAW_FILE_TIMEOUT_SECONDS"
BINANCE_RAW_FILE_MAX_RETRIES_ENV = "BINANCE_RAW_FILE_MAX_RETRIES"
BINANCE_RAW_FILE_S3_ENDPOINT_URL_ENV = "BINANCE_RAW_FILE_S3_ENDPOINT_URL"
BINANCE_RAW_FILE_SPOT_DATA_PATH_ENV = "BINANCE_RAW_FILE_SPOT_DATA_PATH"
BINANCE_RAW_FILE_USDM_DATA_PATH_ENV = "BINANCE_RAW_FILE_USDM_DATA_PATH"
BINANCE_RAW_FILE_PRINT_PROGRESS_ENV = "BINANCE_RAW_FILE_PRINT_PROGRESS"
BINANCE_MARKETS_DATA_SOURCE_UID_ENV = "BINANCE_MARKETS_DATA_SOURCE_UID"
BINANCE_BARS_MAX_WORKERS_ENV = "BINANCE_BARS_JOBS"
BINANCE_BARS_MAX_MEMORY_MB_ENV = "BINANCE_BARS_MAX_MEMORY_MB"
BINANCE_BARS_MAX_PENDING_FRAMES_ENV = "BINANCE_BARS_MAX_PENDING_FRAMES"
BINANCE_BARS_SOFT_RSS_MB_ENV = "BINANCE_BARS_SOFT_RSS_MB"
BINANCE_BARS_HARD_RSS_MB_ENV = "BINANCE_BARS_HARD_RSS_MB"
BINANCE_TRADES_BATCH_UPDATE_DAYS_ENV = "BINANCE_TRADES_DATES_LIMIT_UPDATE"
BINANCE_TRADES_READ_CHUNK_ROWS_ENV = "BINANCE_TRADES_READ_CHUNK_ROWS"

# Names of the MainSequence platform secrets that hold the Binance API credentials. These are
# org-level `Secret` entries (the same secret store every other connector uses), NOT environment
# variables. `account register` reads the API key from here when no --api-key is passed.
BINANCE_API_KEY_SECRET_NAME = "BINANCE_API_KEY"
BINANCE_API_SECRET_SECRET_NAME = "BINANCE_API_SECRET"


@lru_cache(maxsize=8)
def get_platform_secret_value(secret_name: str) -> str | None:
    """Return a MainSequence platform `Secret` value by name, or None if absent.

    Mirrors the resolution pattern shared across the connector projects: look the secret up by name
    via the authenticated MainSequence client and unwrap its (possibly `SecretStr`) value. Raises
    `RuntimeError` only on client/transport failures, not when the secret simply does not exist.
    """

    name = str(secret_name).strip()
    if not name:
        raise ValueError("secret_name must be non-empty")

    try:
        import mainsequence.client as msc
    except Exception as exc:  # pragma: no cover - depends on runtime env
        raise RuntimeError(
            f"Failed to import MainSequence client while resolving secret {name!r}."
        ) from exc

    try:
        secret = msc.Secret.get_or_none(name=name)
    except Exception as exc:
        raise RuntimeError(f"Failed to retrieve MainSequence secret {name!r}.") from exc

    if secret is None or secret.value is None:
        return None
    if hasattr(secret.value, "get_secret_value"):
        return secret.value.get_secret_value()
    return str(secret.value)


__all__ = [
    "BINANCE_API_KEY_SECRET_NAME",
    "BINANCE_API_SECRET_SECRET_NAME",
    "BINANCE_BARS_HARD_RSS_MB_ENV",
    "BINANCE_BARS_MAX_MEMORY_MB_ENV",
    "BINANCE_BARS_MAX_PENDING_FRAMES_ENV",
    "BINANCE_BARS_MAX_WORKERS_ENV",
    "BINANCE_BARS_SOFT_RSS_MB_ENV",
    "BINANCE_COINM_FUTURES_EXCHANGE_INFO_URL",
    "BINANCE_COINM_FUTURES_MARKET_TYPE",
    "BINANCE_COINM_FUTURES_TYPE",
    "BINANCE_COINM_FUTURES_UID_SUFFIX",
    "BINANCE_COINM_FUTURES_VENUE",
    "BINANCE_EXCHANGE_CODE",
    "BINANCE_FUTURES_MARKET_TYPE",
    "BINANCE_FUTURES_TYPE",
    "BINANCE_FUTURES_UID_SUFFIX",
    "BINANCE_FUTURES_VENUE",
    "BINANCE_MARKET_TYPE",
    "BINANCE_MARKETS_DATA_SOURCE_UID_ENV",
    "BINANCE_OPTIONS_EXCHANGE_INFO_URL",
    "BINANCE_OPTIONS_MARKET_TYPE",
    "BINANCE_OPTIONS_UID_SUFFIX",
    "BINANCE_OPTIONS_VENUE",
    "BINANCE_RAW_FILE_CACHE_DIR_ENV",
    "BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS_ENV",
    "BINANCE_RAW_FILE_MAX_RETRIES_ENV",
    "BINANCE_RAW_FILE_MIRROR_ROOT_ENV",
    "BINANCE_RAW_FILE_PRINT_PROGRESS_ENV",
    "BINANCE_RAW_FILE_S3_ENDPOINT_URL_ENV",
    "BINANCE_RAW_FILE_SPOT_DATA_PATH_ENV",
    "BINANCE_RAW_FILE_TIMEOUT_SECONDS_ENV",
    "BINANCE_RAW_FILE_USDM_DATA_PATH_ENV",
    "BINANCE_SPOT_API_ROOT_URL",
    "BINANCE_SPOT_EXCHANGE_INFO_URL",
    "BINANCE_UID_SUFFIX",
    "BINANCE_USDM_FUTURES_API_ROOT_URL",
    "BINANCE_USDM_FUTURES_EXCHANGE_INFO_URL",
    "BINANCE_VENUE",
    "BINANCE_VISION_BASE_URL",
    "BINANCE_VISION_SPOT_DATA_PATH",
    "BINANCE_VISION_USDM_DATA_PATH",
    "BINANCE_WEBSITE_PRODUCTS_URL",
    "BINANCE_TRADES_BATCH_UPDATE_DAYS_ENV",
    "BINANCE_TRADES_READ_CHUNK_ROWS_ENV",
    "COINM_DELIVERY_CONTRACT_TYPES",
    "COINM_PERPETUAL_CONTRACT_TYPE",
    "DEFAULT_CRYPTO_MARKET_SECTOR",
    "DEFAULT_CRYPTO_SECURITY_TYPE",
    "DEFAULT_CRYPTO_SECURITY_TYPE_2",
    "DEFAULT_OPTION_SECURITY_TYPE",
    "PERPETUAL_CONTRACT_TYPE",
    "PROJECT_NAMESPACE",
    "PROJECT_NAMESPACE_SLUG",
    "PROJECT_TABLE_APP",
    "USDM_DELIVERY_CONTRACT_TYPES",
    "get_platform_secret_value",
]
