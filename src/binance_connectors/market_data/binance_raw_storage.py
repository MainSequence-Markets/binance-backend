from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from binance_connectors.http_utils import DEFAULT_USER_AGENT, build_ssl_context
from binance_connectors.settings import (
    BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS_ENV,
    BINANCE_RAW_FILE_CACHE_DIR_ENV,
    BINANCE_RAW_FILE_MAX_RETRIES_ENV,
    BINANCE_RAW_FILE_MIRROR_ROOT_ENV,
    BINANCE_RAW_FILE_PRINT_PROGRESS_ENV,
    BINANCE_RAW_FILE_S3_ENDPOINT_URL_ENV,
    BINANCE_RAW_FILE_TIMEOUT_SECONDS_ENV,
)

from .binance_raw_locations import BinanceRawLocation

LOCAL_MIRROR_SCHEMES = {"", "file"}
S3_MIRROR_SCHEME = "s3"
_TERMINAL_PROGRESS_LOCK = threading.Lock()
_UNKNOWN_LENGTH_PROGRESS_STEP_BYTES = 25 * 1024 * 1024
_KNOWN_LENGTH_PROGRESS_STEP_RATIO = 0.10


@dataclass
class MaterializedRawFile:
    path: Path
    delete_after_use: bool = False

    def cleanup(self) -> None:
        if self.delete_after_use:
            self.path.unlink(missing_ok=True)


@dataclass(frozen=True)
class RawMirrorSyncResult:
    status: Literal["uploaded", "skipped_existing"]
    target_paths: tuple[str, ...]
    uploaded_paths: tuple[str, ...]
    skipped_paths: tuple[str, ...]


class MissingRawFile(RuntimeError):
    pass


class _NullLogger:
    def debug(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
        del args, kwargs


def _env_int(name: str, default: int) -> int:
    raw_value = os.environ.get(name)
    if raw_value is None or raw_value.strip() == "":
        return default
    return int(raw_value)


def _env_bool(name: str, default: bool) -> bool:
    raw_value = os.environ.get(name)
    if raw_value is None or raw_value.strip() == "":
        return default
    return raw_value.strip().lower() not in {"0", "false", "no", "off"}


def _format_progress_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KiB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MiB"
    return f"{num_bytes / (1024 * 1024 * 1024):.2f} GiB"


def _print_terminal_progress(message: str) -> None:
    with _TERMINAL_PROGRESS_LOCK:
        print(message, file=sys.stderr, flush=True)


def candidate_local_path(root: str, relative_path: str) -> Path:
    parsed = urlparse(root)
    if parsed.scheme not in LOCAL_MIRROR_SCHEMES:
        raise ValueError(f"Unsupported local mirror root: {root!r}")
    base_path = Path(parsed.path if parsed.scheme == "file" else root).expanduser()
    return base_path / relative_path


def candidate_remote_url(root: str, relative_path: str) -> str:
    return urljoin(root.rstrip("/") + "/", relative_path)


def parse_s3_root(root: str) -> tuple[str, str]:
    parsed = urlparse(root)
    if parsed.scheme != S3_MIRROR_SCHEME:
        raise ValueError(f"Unsupported S3 mirror root: {root!r}")
    bucket = parsed.netloc.strip()
    prefix = parsed.path.strip("/")
    if not bucket:
        raise ValueError(f"S3 mirror root must include a bucket name: {root!r}")
    return bucket, prefix


def _s3_key(root: str, relative_path: str) -> tuple[str, str]:
    bucket, prefix = parse_s3_root(root)
    key = "/".join(part for part in (prefix, relative_path.strip("/")) if part)
    return bucket, key


def build_s3_client():
    try:
        import boto3
        from botocore.config import Config
    except ModuleNotFoundError as exc:  # pragma: no cover - environment packaging issue.
        raise RuntimeError(
            "S3 raw-file mirrors require boto3, which is a core binance-connectors dependency. "
            "Run `uv sync` to repair the environment."
        ) from exc

    timeout_seconds = _env_int(BINANCE_RAW_FILE_TIMEOUT_SECONDS_ENV, 600)
    endpoint_url = os.environ.get(BINANCE_RAW_FILE_S3_ENDPOINT_URL_ENV)
    region_name = (
        os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION") or "us-east-1"
    )
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        region_name=region_name,
        config=Config(
            s3={"addressing_style": "path"},
            connect_timeout=timeout_seconds,
            read_timeout=timeout_seconds,
        ),
    )


def mirror_path_exists(root: str, relative_path: str) -> bool:
    parsed = urlparse(root)
    if parsed.scheme in LOCAL_MIRROR_SCHEMES:
        return candidate_local_path(root, relative_path).exists()
    if parsed.scheme == S3_MIRROR_SCHEME:
        client = build_s3_client()
        bucket, key = _s3_key(root, relative_path)
        try:
            client.head_object(Bucket=bucket, Key=key)
            return True
        except Exception as exc:  # pragma: no cover - boto3 error surface varies by backend.
            try:
                from botocore.exceptions import ClientError
            except ModuleNotFoundError:
                ClientError = None
            if ClientError is not None and isinstance(exc, ClientError):
                error_code = str(exc.response.get("Error", {}).get("Code", ""))
                if error_code in {"404", "NoSuchKey", "NoSuchBucket", "NotFound"}:
                    return False
            raise RuntimeError(
                f"Failed to check mirror path for {root.rstrip('/')}/{relative_path.strip('/')}: {exc}"
            ) from exc
    raise ValueError("Mirror destination must be a local path, file:// path, or s3:// root.")


def store_file_in_mirror(root: str, *, relative_path: str, source_path: Path) -> str:
    parsed = urlparse(root)
    if parsed.scheme in LOCAL_MIRROR_SCHEMES:
        destination = candidate_local_path(root, relative_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp_destination = destination.with_suffix(destination.suffix + ".part")
        shutil.copy2(source_path, temp_destination)
        temp_destination.replace(destination)
        return str(destination)

    if parsed.scheme == S3_MIRROR_SCHEME:
        client = build_s3_client()
        bucket, key = _s3_key(root, relative_path)
        try:
            client.upload_file(str(source_path), bucket, key)
        except Exception as exc:  # pragma: no cover - boto3 error surface varies by backend.
            raise RuntimeError(
                f"Failed to upload Binance raw file to s3://{bucket}/{key}: {exc}"
            ) from exc
        return f"s3://{bucket}/{key}"

    raise ValueError("Mirror destination must be a local path, file:// path, or s3:// root.")


def _download_s3_object_to_path(
    root: str,
    *,
    relative_path: str,
    destination: Path,
) -> None:
    client = build_s3_client()
    bucket, key = _s3_key(root, relative_path)

    try:
        client.download_file(bucket, key, str(destination))
    except Exception as exc:  # pragma: no cover - boto3 error surface varies by backend.
        try:
            from botocore.exceptions import ClientError
        except ModuleNotFoundError:
            ClientError = None

        if ClientError is not None and isinstance(exc, ClientError):
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            if error_code in {"404", "NoSuchKey", "NoSuchBucket", "NotFound"}:
                raise MissingRawFile(f"s3://{bucket}/{key}") from exc
        raise RuntimeError(
            f"Failed to download Binance raw file from s3://{bucket}/{key}: {exc}"
        ) from exc


def _download_s3_to_cache_or_temp(
    root: str, *, relative_path: str, cache_path: Path | None
) -> MaterializedRawFile:
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = cache_path.with_suffix(cache_path.suffix + ".part")
        try:
            _download_s3_object_to_path(root, relative_path=relative_path, destination=temp_path)
            temp_path.replace(cache_path)
            return MaterializedRawFile(path=cache_path)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp_file:
        temp_path = Path(temp_file.name)
    try:
        _download_s3_object_to_path(root, relative_path=relative_path, destination=temp_path)
        return MaterializedRawFile(path=temp_path, delete_after_use=True)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _download_url_to_path(
    url: str,
    *,
    destination: Path,
    timeout_seconds: int,
    progress_label: str | None = None,
) -> None:
    show_progress = _env_bool(BINANCE_RAW_FILE_PRINT_PROGRESS_ENV, False)
    label = progress_label or url
    request = Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urlopen(request, context=build_ssl_context(), timeout=timeout_seconds) as response:
        total_bytes_header = response.headers.get("Content-Length")
        total_bytes = (
            int(total_bytes_header) if total_bytes_header and total_bytes_header.isdigit() else None
        )
        downloaded_bytes = 0
        next_ratio_report = _KNOWN_LENGTH_PROGRESS_STEP_RATIO
        next_bytes_report = _UNKNOWN_LENGTH_PROGRESS_STEP_BYTES
        if show_progress:
            if total_bytes is None:
                _print_terminal_progress(f"[download] starting {label}")
            else:
                _print_terminal_progress(
                    f"[download] starting {label} (total {_format_progress_bytes(total_bytes)})"
                )
        with destination.open("wb") as handle:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                downloaded_bytes += len(chunk)
                if not show_progress:
                    continue
                if total_bytes is not None:
                    if total_bytes > 0 and downloaded_bytes / total_bytes >= next_ratio_report:
                        _print_terminal_progress(
                            "[download] "
                            f"{label}: {_format_progress_bytes(downloaded_bytes)} / "
                            f"{_format_progress_bytes(total_bytes)} "
                            f"({(downloaded_bytes / total_bytes) * 100:.1f}%)"
                        )
                        while next_ratio_report <= downloaded_bytes / total_bytes:
                            next_ratio_report += _KNOWN_LENGTH_PROGRESS_STEP_RATIO
                elif downloaded_bytes >= next_bytes_report:
                    _print_terminal_progress(
                        f"[download] {label}: {_format_progress_bytes(downloaded_bytes)} downloaded"
                    )
                    while next_bytes_report <= downloaded_bytes:
                        next_bytes_report += _UNKNOWN_LENGTH_PROGRESS_STEP_BYTES
        if show_progress:
            if total_bytes is None:
                _print_terminal_progress(
                    f"[download] completed {label}: {_format_progress_bytes(downloaded_bytes)}"
                )
            else:
                _print_terminal_progress(
                    "[download] completed "
                    f"{label}: {_format_progress_bytes(downloaded_bytes)} / "
                    f"{_format_progress_bytes(total_bytes)} (100.0%)"
                )


def _download_to_cache_or_temp(
    url: str,
    *,
    cache_path: Path | None,
    progress_label: str | None = None,
) -> MaterializedRawFile:
    timeout_seconds = _env_int(BINANCE_RAW_FILE_TIMEOUT_SECONDS_ENV, 600)
    max_retries = _env_int(BINANCE_RAW_FILE_MAX_RETRIES_ENV, 3)
    last_error: Exception | None = None

    for attempt in range(1, max_retries + 1):
        try:
            if cache_path is not None:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                temp_path = cache_path.with_suffix(cache_path.suffix + ".part")
                _download_url_to_path(
                    url,
                    destination=temp_path,
                    timeout_seconds=timeout_seconds,
                    progress_label=progress_label,
                )
                temp_path.replace(cache_path)
                return MaterializedRawFile(path=cache_path)

            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp_file:
                temp_path = Path(temp_file.name)
            try:
                _download_url_to_path(
                    url,
                    destination=temp_path,
                    timeout_seconds=timeout_seconds,
                    progress_label=progress_label,
                )
            except Exception:
                temp_path.unlink(missing_ok=True)
                raise
            return MaterializedRawFile(path=temp_path, delete_after_use=True)
        except HTTPError as exc:
            if exc.code == 404:
                raise MissingRawFile(url) from exc
            last_error = exc
        except URLError as exc:
            last_error = exc
        except Exception as exc:  # pragma: no cover - transport-layer fallback.
            last_error = exc

        if cache_path is not None:
            cache_path.with_suffix(cache_path.suffix + ".part").unlink(missing_ok=True)
        if attempt == max_retries:
            break

    if last_error is None:
        raise MissingRawFile(url)
    raise RuntimeError(
        f"Failed to download Binance raw file from {url}: {last_error}"
    ) from last_error


def download_url_to_temp(url: str, *, progress_label: str | None = None) -> MaterializedRawFile:
    return _download_to_cache_or_temp(url, cache_path=None, progress_label=progress_label)


def materialize_raw_zip_file(
    *,
    relative_path: str,
    primary_url: str,
    mirror_relative_paths: tuple[str, ...] = (),
    logger=None,
    allow_primary_download_on_miss: bool | None = None,
) -> MaterializedRawFile:
    logger = logger or _NullLogger()
    cache_root = os.environ.get(BINANCE_RAW_FILE_CACHE_DIR_ENV)
    if cache_root:
        cache_path = Path(cache_root).expanduser() / relative_path
        if cache_path.exists():
            logger.debug("Using cached Binance raw file %s", cache_path)
            return MaterializedRawFile(path=cache_path)
    else:
        cache_path = None

    mirror_relative_paths = mirror_relative_paths or (relative_path,)
    mirror_root = os.environ.get(BINANCE_RAW_FILE_MIRROR_ROOT_ENV)
    if mirror_root:
        parsed = urlparse(mirror_root)
        if parsed.scheme in LOCAL_MIRROR_SCHEMES:
            for candidate_relative_path in mirror_relative_paths:
                mirror_path = candidate_local_path(mirror_root, candidate_relative_path)
                if mirror_path.exists():
                    logger.debug("Using mirrored Binance raw file %s", mirror_path)
                    return MaterializedRawFile(path=mirror_path)
        elif parsed.scheme in {"http", "https"}:
            for candidate_relative_path in mirror_relative_paths:
                mirror_url = candidate_remote_url(mirror_root, candidate_relative_path)
                try:
                    return _download_to_cache_or_temp(
                        mirror_url,
                        cache_path=cache_path,
                        progress_label=candidate_relative_path,
                    )
                except MissingRawFile:
                    logger.debug("Mirror miss for %s", mirror_url)
        elif parsed.scheme == S3_MIRROR_SCHEME:
            for candidate_relative_path in mirror_relative_paths:
                try:
                    return _download_s3_to_cache_or_temp(
                        mirror_root,
                        relative_path=candidate_relative_path,
                        cache_path=cache_path,
                    )
                except MissingRawFile:
                    logger.debug(
                        "Mirror miss for %s/%s", mirror_root.rstrip("/"), candidate_relative_path
                    )
        else:
            raise ValueError(
                f"{BINANCE_RAW_FILE_MIRROR_ROOT_ENV} must be a local path, file:// path, "
                "HTTP/HTTPS root, or s3://bucket[/prefix] root."
            )

        if allow_primary_download_on_miss is None:
            allow_primary_download_on_miss = _env_bool(
                BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS_ENV,
                True,
            )
        if not allow_primary_download_on_miss:
            raise MissingRawFile(relative_path)

    return _download_to_cache_or_temp(
        primary_url,
        cache_path=cache_path,
        progress_label=relative_path,
    )


def sync_raw_location_to_mirror(
    *,
    location: BinanceRawLocation,
    destination_root: str,
) -> RawMirrorSyncResult:
    target_path = (
        location.mirror_relative_paths[0]
        if location.mirror_relative_paths
        else location.relative_path
    )
    target_paths = (target_path,)

    if mirror_path_exists(destination_root, target_path):
        return RawMirrorSyncResult(
            status="skipped_existing",
            target_paths=target_paths,
            uploaded_paths=(),
            skipped_paths=target_paths,
        )

    upload_paths = target_paths

    downloaded = download_url_to_temp(
        location.primary_url,
        progress_label=location.relative_path,
    )
    try:
        for relative_path in upload_paths:
            store_file_in_mirror(
                destination_root,
                relative_path=relative_path,
                source_path=downloaded.path,
            )
    finally:
        downloaded.cleanup()

    return RawMirrorSyncResult(
        status="uploaded",
        target_paths=target_paths,
        uploaded_paths=upload_paths,
        skipped_paths=(),
    )


__all__ = [
    "LOCAL_MIRROR_SCHEMES",
    "MaterializedRawFile",
    "MissingRawFile",
    "RawMirrorSyncResult",
    "S3_MIRROR_SCHEME",
    "build_s3_client",
    "candidate_local_path",
    "candidate_remote_url",
    "download_url_to_temp",
    "materialize_raw_zip_file",
    "mirror_path_exists",
    "parse_s3_root",
    "store_file_in_mirror",
    "sync_raw_location_to_mirror",
]
