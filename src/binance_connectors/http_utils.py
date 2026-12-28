"""Shared HTTP helpers for Binance connector fetches."""

from __future__ import annotations

import gzip
import json
import os
import ssl
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_USER_AGENT = "mainsequence-binance-connectors"
CA_BUNDLE_ENV_VARS = (
    "MAINSEQUENCE_SSL_CA_FILE",
    "SSL_CERT_FILE",
    "REQUESTS_CA_BUNDLE",
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _env_configured_ca_file() -> str | None:
    for env_var in CA_BUNDLE_ENV_VARS:
        configured_path = os.environ.get(env_var)
        if configured_path:
            return configured_path
    return None


def _macos_certifi_bundle() -> str | None:
    try:
        import certifi
    except ImportError:
        certifi = None

    if certifi is not None:
        return certifi.where()

    python_version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    bundle_path = (
        _repo_root() / ".venv" / "lib" / python_version / "site-packages" / "certifi" / "cacert.pem"
    )
    if bundle_path.is_file():
        return str(bundle_path)
    return None


def _ca_bundle_for_runtime() -> str | None:
    configured_path = _env_configured_ca_file()
    if configured_path:
        return configured_path

    # Python.org macOS builds often do not inherit the system trust store
    # cleanly. Prefer a certifi bundle when one is available.
    if sys.platform == "darwin":
        return _macos_certifi_bundle()
    return None


def build_ssl_context() -> ssl.SSLContext:
    ca_bundle = _ca_bundle_for_runtime()
    if ca_bundle:
        return ssl.create_default_context(cafile=ca_bundle)
    return ssl.create_default_context()


def fetch_text(url: str, *, source_name: str) -> str:
    request = Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    try:
        with urlopen(request, context=build_ssl_context()) as response:
            response_bytes = response.read()
            content_encoding = (response.headers.get("Content-Encoding") or "").lower()
            if content_encoding == "gzip" or response_bytes[:2] == b"\x1f\x8b":
                response_bytes = gzip.decompress(response_bytes)
            charset = response.headers.get_content_charset("utf-8") or "utf-8"
            try:
                return response_bytes.decode(charset)
            except LookupError:
                return response_bytes.decode("utf-8")
    except HTTPError as exc:
        raise RuntimeError(f"{source_name} request failed with HTTP {exc.code}") from exc
    except URLError as exc:
        if isinstance(exc.reason, ssl.SSLCertVerificationError):
            env_var_list = ", ".join(CA_BUNDLE_ENV_VARS)
            raise RuntimeError(
                f"{source_name} request failed: {exc.reason}. "
                f"On macOS, prefer the project .venv interpreter or set one of "
                f"{env_var_list} to a trusted CA bundle."
            ) from exc
        raise RuntimeError(f"{source_name} request failed: {exc.reason}") from exc


def fetch_json(url: str, *, source_name: str) -> dict[str, Any]:
    return json.loads(fetch_text(url, source_name=source_name))


def fetch_json_with_retry(
    url: str,
    *,
    source_name: str,
    max_retries: int,
    retry_delay_seconds: float,
    fetcher: Callable[..., dict[str, Any]] = fetch_json,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Fetch JSON with a bounded retry policy while retaining sanitized source errors."""
    if max_retries < 0:
        raise ValueError("max_retries must not be negative.")
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            return fetcher(url, source_name=source_name)
        except (RuntimeError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt == max_retries:
                break
            sleeper(retry_delay_seconds)
    raise RuntimeError(
        f"{source_name} request failed after {max_retries + 1} attempt(s)."
    ) from last_error
