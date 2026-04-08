from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd
from tqdm import tqdm

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _load_repo_env() -> None:
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_repo_env()

from src.binance_raw_locations import (  # noqa: E402
    SPOT_SOURCE_KIND,
    USDM_PERPETUAL_SOURCE_KIND,
    TradeProcessingChunk,
    legacy_flat_mirror_data_path,
    mirror_data_path,
    normalize_binance_symbol_input,
    normalize_frequency_id,
    trade_relative_location,
)
from src.binance_raw_storage import build_s3_client, parse_s3_root  # noqa: E402
from src.settings import BINANCE_RAW_FILE_MIRROR_ROOT_ENV  # noqa: E402

SPOT_ASSET_CLASS = "spot"
USDM_FUTURE_ASSET_CLASS = "usdm-future"
BOTH_ASSET_CLASS = "both"
TRADES_FILENAME_RE = re.compile(
    r"^(?P<symbol>[A-Z0-9]+)-trades-(?P<date>\d{4}-\d{2}(?:-\d{2})?)\.zip$"
)
KLINES_FILENAME_RE = re.compile(
    r"^(?P<symbol>[A-Z0-9]+)-(?P<frequency>[0-9]+[A-Za-z]+)-(?P<date>\d{4}-\d{2}(?:-\d{2})?)\.zip$"
)
UTC = dt.timezone.utc


@dataclass(frozen=True)
class MigrationPlanItem:
    asset_class: str
    source_kind: str
    source_relative_path: str
    target_relative_path: str
    filename: str


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Reorganize flat Binance raw zip files stored in an S3-compatible mirror into the "
            "canonical nested layout under the configured spot and USD-M prefixes."
        ),
    )
    return parser


def _asset_classes_for_request(asset_class: str) -> list[str]:
    if asset_class == BOTH_ASSET_CLASS:
        return [SPOT_ASSET_CLASS, USDM_FUTURE_ASSET_CLASS]
    return [asset_class]


def _source_kind_for_asset_class(asset_class: str) -> str:
    if asset_class == SPOT_ASSET_CLASS:
        return SPOT_SOURCE_KIND
    if asset_class == USDM_FUTURE_ASSET_CLASS:
        return USDM_PERPETUAL_SOURCE_KIND
    raise ValueError(f"Unsupported asset class: {asset_class!r}")


def _timestamp_for_date_token(date_token: str) -> tuple[pd.Timestamp, bool]:
    if len(date_token) == 10:
        return pd.Timestamp(date_token, tz=UTC), True
    return pd.Timestamp(f"{date_token}-01", tz=UTC), False


def _target_relative_path_for_flat_kline_file(
    *,
    source_kind: str,
    symbol: str,
    frequency_id: str,
    date_token: str,
) -> str:
    chunk_date, is_daily = _timestamp_for_date_token(date_token)
    normalized_symbol = normalize_binance_symbol_input(symbol)
    normalized_frequency = normalize_frequency_id(frequency_id)
    mirror_root = mirror_data_path(source_kind)
    folder = "daily" if is_daily else "monthly"
    normalized_date_token = chunk_date.strftime("%Y-%m-%d" if is_daily else "%Y-%m")
    filename = f"{normalized_symbol}-{normalized_frequency}-{normalized_date_token}.zip"
    return f"{mirror_root}/{folder}/klines/{normalized_symbol}/{normalized_frequency}/{filename}"


def target_relative_path_for_flat_file(*, source_kind: str, source_relative_path: str) -> str:
    filename = Path(source_relative_path).name

    trade_match = TRADES_FILENAME_RE.fullmatch(filename)
    if trade_match is not None:
        chunk_date, is_daily = _timestamp_for_date_token(trade_match.group("date"))
        location = trade_relative_location(
            source_kind=source_kind,
            binance_symbol=trade_match.group("symbol"),
            chunk=TradeProcessingChunk(date=chunk_date, is_daily=is_daily),
        )
        return location.mirror_relative_paths[0]

    kline_match = KLINES_FILENAME_RE.fullmatch(filename)
    if kline_match is not None:
        return _target_relative_path_for_flat_kline_file(
            source_kind=source_kind,
            symbol=kline_match.group("symbol"),
            frequency_id=kline_match.group("frequency"),
            date_token=kline_match.group("date"),
        )

    raise ValueError(f"Unsupported Binance raw filename: {filename!r}")


def _iter_flat_relative_paths(*, mirror_root: str, asset_class: str):
    source_kind = _source_kind_for_asset_class(asset_class)
    legacy_prefix = legacy_flat_mirror_data_path(source_kind).strip("/")
    client = build_s3_client()
    bucket, root_prefix = parse_s3_root(mirror_root)
    key_prefix = "/".join(part for part in (root_prefix, legacy_prefix) if part)
    list_prefix = key_prefix.rstrip("/") + "/"
    paginator = client.get_paginator("list_objects_v2")

    for page in paginator.paginate(Bucket=bucket, Prefix=list_prefix):
        for entry in page.get("Contents", []):
            key = entry["Key"]
            relative_path = key[len(root_prefix) + 1 :] if root_prefix else key
            remainder = relative_path[len(legacy_prefix) + 1 :]
            if "/" in remainder or not remainder.endswith(".zip"):
                continue
            yield relative_path


def build_migration_plan(*, mirror_root: str, asset_class: str) -> list[MigrationPlanItem]:
    plan: list[MigrationPlanItem] = []
    for requested_asset_class in _asset_classes_for_request(asset_class):
        source_kind = _source_kind_for_asset_class(requested_asset_class)
        for source_relative_path in _iter_flat_relative_paths(
            mirror_root=mirror_root,
            asset_class=requested_asset_class,
        ):
            plan.append(
                MigrationPlanItem(
                    asset_class=requested_asset_class,
                    source_kind=source_kind,
                    source_relative_path=source_relative_path,
                    target_relative_path=target_relative_path_for_flat_file(
                        source_kind=source_kind,
                        source_relative_path=source_relative_path,
                    ),
                    filename=Path(source_relative_path).name,
                )
            )
    return plan


def _object_exists(*, client, bucket: str, key: str) -> bool:
    try:
        client.head_object(Bucket=bucket, Key=key)
        return True
    except Exception:
        return False


def _relative_to_key(*, mirror_root: str, relative_path: str) -> tuple[str, str]:
    bucket, prefix = parse_s3_root(mirror_root)
    key = "/".join(part for part in (prefix, relative_path.strip("/")) if part)
    return bucket, key


def _apply_migration_plan(
    *,
    mirror_root: str,
    plan: list[MigrationPlanItem],
) -> dict[str, object]:
    client = build_s3_client()
    summary = {
        "planned_files": len(plan),
        "moved_files": 0,
        "skipped_existing_target_files": 0,
        "deleted_source_files": 0,
        "failed_files": 0,
        "results": [],
    }

    for item in tqdm(plan, desc="Migrating Binance raw mirror layout", unit="file"):
        source_bucket, source_key = _relative_to_key(
            mirror_root=mirror_root,
            relative_path=item.source_relative_path,
        )
        target_bucket, target_key = _relative_to_key(
            mirror_root=mirror_root,
            relative_path=item.target_relative_path,
        )
        result = {
            "asset_class": item.asset_class,
            "source_relative_path": item.source_relative_path,
            "target_relative_path": item.target_relative_path,
            "status": "pending",
        }
        try:
            target_exists = _object_exists(client=client, bucket=target_bucket, key=target_key)
            if target_exists:
                summary["skipped_existing_target_files"] += 1
                result["status"] = "skipped_existing_target"
                if source_key != target_key:
                    client.delete_object(Bucket=source_bucket, Key=source_key)
                    summary["deleted_source_files"] += 1
                    result["status"] = "deleted_legacy_source"
            else:
                client.copy_object(
                    Bucket=target_bucket,
                    Key=target_key,
                    CopySource={"Bucket": source_bucket, "Key": source_key},
                )
                if source_key != target_key:
                    client.delete_object(Bucket=source_bucket, Key=source_key)
                    summary["deleted_source_files"] += 1
                summary["moved_files"] += 1
                result["status"] = "moved"
        except Exception as exc:
            summary["failed_files"] += 1
            result["status"] = "failed"
            result["error"] = str(exc)
        summary["results"].append(result)

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if argv:
        parser.error(
            "This script does not accept CLI arguments. Configure the source mirror in "
            f"{BINANCE_RAW_FILE_MIRROR_ROOT_ENV} and run it without flags."
        )

    mirror_root = os.environ.get(BINANCE_RAW_FILE_MIRROR_ROOT_ENV)
    if not mirror_root:
        parser.error(f"{BINANCE_RAW_FILE_MIRROR_ROOT_ENV} must be set")
    if not mirror_root.startswith("s3://"):
        parser.error(f"{BINANCE_RAW_FILE_MIRROR_ROOT_ENV} must be an s3://bucket[/prefix] root")

    plan = build_migration_plan(
        mirror_root=mirror_root,
        asset_class=BOTH_ASSET_CLASS,
    )
    summary: dict[str, object] = {
        "mirror_root": mirror_root,
        "asset_class": BOTH_ASSET_CLASS,
        "planned_files": len(plan),
    }

    summary["plan"] = [asdict(item) for item in plan]
    summary.update(
        _apply_migration_plan(
            mirror_root=mirror_root,
            plan=plan,
        )
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
