from __future__ import annotations

import csv
import io
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..http_utils import fetch_json, fetch_text
from ..settings import BINANCE_WEBSITE_PRODUCTS_URL

BINANCE_MARKETS_OVERVIEW_URL = "https://www.binance.com/en/markets/overview"
DEFAULT_MARKET_CAP_BUCKET_NAME = "BinanceConnectors"
DEFAULT_MARKET_CAP_ARTIFACT_PREFIX = "market_cap"
DEFAULT_MARKET_CAP_CREATED_BY_RESOURCE_NAME = "binance-market-cap-extractor"

USD_STABLE_ASSETS = {
    "USDT",
    "USDC",
    "FDUSD",
    "BUSD",
    "TUSD",
    "USDP",
    "PYUSD",
    "DAI",
}
PREFERRED_QUOTES = (
    "USDT",
    "USDC",
    "FDUSD",
    "BUSD",
    "TUSD",
    "USDP",
    "PYUSD",
    "DAI",
    "BTC",
    "ETH",
    "BNB",
)


@dataclass(frozen=True)
class MarketCapEntry:
    rank: int
    symbol: str
    asset_name: str
    selected_pair: str
    quote_asset: str
    price_usd: Decimal
    circulating_supply: Decimal
    market_cap_usd: Decimal


def _parse_decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _load_binance_website_products(
    url: str = BINANCE_WEBSITE_PRODUCTS_URL,
) -> list[dict[str, Any]]:
    response = fetch_json(url, source_name="Binance website products")
    if not response.get("success"):
        raise RuntimeError(f"Binance website products request was not successful: {response}")

    data = response.get("data")
    if not isinstance(data, list):
        raise RuntimeError("Binance website products response is missing the expected data list")

    return [
        product
        for product in data
        if isinstance(product, dict)
        and product.get("st") == "TRADING"
        and not product.get("etf", False)
    ]


def _build_asset_usd_rates(products: list[dict[str, Any]]) -> dict[str, Decimal]:
    usd_rates = {asset: Decimal("1") for asset in USD_STABLE_ASSETS}
    changed = True

    while changed:
        changed = False
        for product in products:
            base_asset = str(product.get("b") or "").upper()
            quote_asset = str(product.get("q") or "").upper()
            last_price = _parse_decimal(product.get("c"))
            if not base_asset or not quote_asset or last_price is None or last_price <= 0:
                continue

            base_rate = usd_rates.get(base_asset)
            quote_rate = usd_rates.get(quote_asset)

            if quote_rate is not None and base_rate is None:
                usd_rates[base_asset] = last_price * quote_rate
                changed = True
            elif base_rate is not None and quote_rate is None:
                usd_rates[quote_asset] = base_rate / last_price
                changed = True

    return usd_rates


def _quote_priority(quote_asset: str) -> int:
    try:
        return PREFERRED_QUOTES.index(quote_asset)
    except ValueError:
        return len(PREFERRED_QUOTES)


def _select_representative_product(products: list[dict[str, Any]]) -> dict[str, Any]:
    def sort_key(product: dict[str, Any]) -> tuple[int, Decimal]:
        quote_asset = str(product.get("q") or "").upper()
        quote_volume = _parse_decimal(product.get("qv")) or Decimal("0")
        return (_quote_priority(quote_asset), -quote_volume)

    return sorted(products, key=sort_key)[0]


def extract_market_cap_symbols(top_n: int = 100) -> list[MarketCapEntry]:
    if top_n <= 0:
        raise ValueError("top_n must be greater than 0")

    products = _load_binance_website_products()
    usd_rates = _build_asset_usd_rates(products)

    asset_products: dict[str, list[dict[str, Any]]] = {}
    for product in products:
        base_asset = str(product.get("b") or "").upper()
        if not base_asset:
            continue
        asset_products.setdefault(base_asset, []).append(product)

    candidates: list[MarketCapEntry] = []
    for asset_symbol, products_for_asset in asset_products.items():
        asset_usd_rate = usd_rates.get(asset_symbol)
        representative = _select_representative_product(products_for_asset)
        circulating_supply = _parse_decimal(representative.get("cs"))
        if asset_usd_rate is None or circulating_supply is None or circulating_supply <= 0:
            continue

        market_cap = asset_usd_rate * circulating_supply
        candidates.append(
            MarketCapEntry(
                rank=0,
                symbol=asset_symbol,
                asset_name=str(representative.get("an") or asset_symbol),
                selected_pair=str(representative.get("s") or asset_symbol),
                quote_asset=str(representative.get("q") or ""),
                price_usd=asset_usd_rate,
                circulating_supply=circulating_supply,
                market_cap_usd=market_cap,
            )
        )

    top_entries = sorted(candidates, key=lambda entry: entry.market_cap_usd, reverse=True)[:top_n]
    return [
        MarketCapEntry(
            rank=index,
            symbol=entry.symbol,
            asset_name=entry.asset_name,
            selected_pair=entry.selected_pair,
            quote_asset=entry.quote_asset,
            price_usd=entry.price_usd,
            circulating_supply=entry.circulating_supply,
            market_cap_usd=entry.market_cap_usd,
        )
        for index, entry in enumerate(top_entries, start=1)
    ]


class MarketCapArtifactNotFoundError(RuntimeError):
    """The market-cap Artifact is not in its Bucket, or the caller cannot see it."""


class MarketCapArtifactAccessError(RuntimeError):
    """Main Sequence refused the caller an action on the market-cap Artifact or its Bucket."""


# What each step of the Artifact path needs (platform access policies).
MARKET_CAP_ARTIFACT_POLICIES = (
    "Reading the snapshot needs `viewer` on the Artifact. Writing it needs `contributor` on the "
    "Bucket to create it, and `editor` on the Artifact to replace or delete it. The people who "
    "own the Bucket and the Artifact attach these policies."
)


def _access_refusal(
    exc: Exception,
    *,
    action: str,
    artifact_name: str,
    bucket_name: str,
) -> MarketCapArtifactAccessError | None:
    """Explain the SDK's typed refusal (HTTP 403), or return None for any other error."""
    try:
        from mainsequence.client.exceptions import PermissionDeniedError
    except ImportError:
        return None

    if not isinstance(exc, PermissionDeniedError):
        return None
    payload = exc.payload if isinstance(exc.payload, dict) else {}
    required = payload.get("required_action")
    granting = ", ".join(str(policy) for policy in payload.get("granting_policies") or ())
    missing = ""
    if required:
        missing = f" It needs `{required}`" + (f", which {granting} grant." if granting else ".")
    return MarketCapArtifactAccessError(
        f"Main Sequence refused to {action} the market-cap Artifact {artifact_name!r} in bucket "
        f"{bucket_name!r}.{missing} {MARKET_CAP_ARTIFACT_POLICIES}"
    )


def get_or_create_market_cap_bucket(bucket_name: str = DEFAULT_MARKET_CAP_BUCKET_NAME) -> Any:
    from mainsequence.client import Bucket

    bucket = Bucket.get_or_none(name=bucket_name)
    if bucket is not None:
        return bucket

    try:
        return Bucket.create(name=bucket_name)
    except Exception:
        bucket = Bucket.get_or_none(name=bucket_name)
        if bucket is None:
            raise
        return bucket


def _write_market_cap_csv(
    csv_path: Path,
    *,
    entries: list[MarketCapEntry],
    extracted_at: str,
) -> None:
    with csv_path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(
            csv_file,
            fieldnames=[
                "rank",
                "symbol",
                "asset_name",
                "selected_pair",
                "quote_asset",
                "price_usd",
                "circulating_supply",
                "market_cap_usd",
                "source_url",
                "source_api_url",
                "extracted_at_utc",
            ],
        )
        writer.writeheader()
        for entry in entries:
            writer.writerow(
                {
                    "rank": entry.rank,
                    "symbol": entry.symbol,
                    "asset_name": entry.asset_name,
                    "selected_pair": entry.selected_pair,
                    "quote_asset": entry.quote_asset,
                    "price_usd": format(entry.price_usd, "f"),
                    "circulating_supply": format(entry.circulating_supply, "f"),
                    "market_cap_usd": format(entry.market_cap_usd, "f"),
                    "source_url": BINANCE_MARKETS_OVERVIEW_URL,
                    "source_api_url": BINANCE_WEBSITE_PRODUCTS_URL,
                    "extracted_at_utc": extracted_at,
                }
            )


def _default_market_cap_artifact_name(top_n: int) -> str:
    return f"{DEFAULT_MARKET_CAP_ARTIFACT_PREFIX}_top_{top_n}.csv"


def _looks_like_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _coerce_artifact_content_to_text(content: Any) -> str:
    if hasattr(content, "read"):
        raw_content = content.read()
    elif hasattr(content, "getvalue"):
        raw_content = content.getvalue()
    else:
        raw_content = content

    if isinstance(raw_content, (bytes, bytearray)):
        return bytes(raw_content).decode("utf-8")

    if isinstance(raw_content, str):
        stripped_content = raw_content.strip()
        if _looks_like_http_url(stripped_content):
            return fetch_text(
                stripped_content,
                source_name="Market-cap artifact content",
            )
        try:
            potential_path = Path(stripped_content)
        except OSError:
            potential_path = None
        if potential_path is not None and potential_path.exists():
            return potential_path.read_text(encoding="utf-8")
        return raw_content

    raise RuntimeError(
        "Unsupported Artifact content type for market-cap state. Expected a readable stream, "
        "bytes, a string path, or an HTTP(S) URL."
    )


def _parse_market_cap_entries_csv(csv_text: str) -> list[MarketCapEntry]:
    reader = csv.DictReader(io.StringIO(csv_text))
    entries: list[MarketCapEntry] = []

    for row in reader:
        rank_text = str(row.get("rank") or "").strip()
        symbol = str(row.get("symbol") or "").strip().upper()
        if not rank_text or not symbol:
            continue

        price_usd = _parse_decimal(row.get("price_usd"))
        circulating_supply = _parse_decimal(row.get("circulating_supply"))
        market_cap_usd = _parse_decimal(row.get("market_cap_usd"))
        if price_usd is None or circulating_supply is None or market_cap_usd is None:
            raise RuntimeError(
                f"Market-cap artifact row for {symbol} is missing numeric pricing fields."
            )

        entries.append(
            MarketCapEntry(
                rank=int(rank_text),
                symbol=symbol,
                asset_name=str(row.get("asset_name") or symbol),
                selected_pair=str(row.get("selected_pair") or symbol),
                quote_asset=str(row.get("quote_asset") or "").upper(),
                price_usd=price_usd,
                circulating_supply=circulating_supply,
                market_cap_usd=market_cap_usd,
            )
        )

    if not entries:
        raise RuntimeError("Market-cap artifact did not contain any rows.")

    return sorted(entries, key=lambda entry: entry.rank)


def load_market_cap_state_artifact(
    *,
    top_n: int = 100,
    bucket_name: str = DEFAULT_MARKET_CAP_BUCKET_NAME,
    artifact_name: str | None = None,
) -> list[MarketCapEntry]:
    from mainsequence.client import Artifact

    artifact_filename = artifact_name or _default_market_cap_artifact_name(top_n)
    try:
        artifact = Artifact.get_or_none(
            name=artifact_filename,
            bucket_name=bucket_name,
        )
    except Exception as exc:
        refusal = _access_refusal(
            exc, action="read", artifact_name=artifact_filename, bucket_name=bucket_name
        )
        if refusal is None:
            raise
        raise refusal from exc
    if artifact is None:
        raise MarketCapArtifactNotFoundError(
            f"Market-cap artifact {artifact_filename!r} was not found in bucket "
            f"{bucket_name!r}."
        )

    return _parse_market_cap_entries_csv(_coerce_artifact_content_to_text(artifact.content))


def upload_market_cap_state_artifact(
    *,
    top_n: int = 100,
    bucket_name: str = DEFAULT_MARKET_CAP_BUCKET_NAME,
    artifact_name: str | None = None,
    created_by_resource_name: str = DEFAULT_MARKET_CAP_CREATED_BY_RESOURCE_NAME,
    entries: list[MarketCapEntry] | None = None,
) -> Any:
    from mainsequence.client import Artifact

    entries = entries or extract_market_cap_symbols(top_n=top_n)
    extracted_at = datetime.now(timezone.utc).isoformat()
    artifact_filename = artifact_name or _default_market_cap_artifact_name(top_n)

    temp_path: Path | None = None
    try:
        bucket = get_or_create_market_cap_bucket(bucket_name=bucket_name)
        with tempfile.NamedTemporaryFile(
            mode="w",
            newline="",
            encoding="utf-8",
            suffix=".csv",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
        _write_market_cap_csv(temp_path, entries=entries, extracted_at=extracted_at)

        existing_artifact = Artifact.get_or_none(
            name=artifact_filename,
            bucket_name=bucket.name,
        )
        if existing_artifact is not None:
            existing_artifact.delete()

        return Artifact.upload_file(
            filepath=str(temp_path),
            name=artifact_filename,
            bucket_name=bucket.name,
        )
    except Exception as exc:
        refusal = _access_refusal(
            exc, action="write", artifact_name=artifact_filename, bucket_name=bucket_name
        )
        if refusal is None:
            raise
        raise refusal from exc
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def get_market_cap_entries(
    *,
    top_n: int = 100,
    force_refresh: bool = False,
    bucket_name: str = DEFAULT_MARKET_CAP_BUCKET_NAME,
    artifact_name: str | None = None,
) -> list[MarketCapEntry]:
    if force_refresh:
        entries = extract_market_cap_symbols(top_n=top_n)
        upload_market_cap_state_artifact(
            top_n=top_n,
            bucket_name=bucket_name,
            artifact_name=artifact_name,
            entries=entries,
        )
        return entries

    # A refusal (MarketCapArtifactAccessError) propagates with the policy it needs; only a
    # missing snapshot is rebuilt.
    try:
        return load_market_cap_state_artifact(
            top_n=top_n,
            bucket_name=bucket_name,
            artifact_name=artifact_name,
        )
    except MarketCapArtifactNotFoundError:
        pass

    entries = extract_market_cap_symbols(top_n=top_n)
    upload_market_cap_state_artifact(
        top_n=top_n,
        bucket_name=bucket_name,
        artifact_name=artifact_name,
        entries=entries,
    )
    return entries
