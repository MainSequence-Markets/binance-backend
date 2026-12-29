from __future__ import annotations

import datetime as dt
import json
import logging
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from binance_connectors.settings import FAMILY, INSTRUMENT_CLASS, QUOTE
from binance_connectors.venue import TradingClient, instrument_id

logger = logging.getLogger(__name__)

AssetRegistrationProgressCallback = Callable[[str, str, str | None], None]


def _emit_registration_progress(
    progress: AssetRegistrationProgressCallback | None,
    step_key: str,
    status: str,
    message: str,
) -> None:
    if progress is not None:
        progress(step_key, status, message)


class BinanceAssetRecord(BaseModel):
    """Provider-native Binance asset record used as the registration authority."""

    model_config = ConfigDict(frozen=True)

    binance_asset_id: uuid.UUID
    symbol: str
    name: str | None = None
    exchange: str | None = None
    asset_class: str
    status: str
    tradable: bool
    marginable: bool | None = None
    shortable: bool | None = None
    easy_to_borrow: bool | None = None
    fractionable: bool | None = None
    attributes: list[str] = Field(default_factory=list)
    raw_payload: dict[str, Any] | None = None


class RegisteredBinanceAssetReference(BaseModel):
    """Canonical asset identity retained from an earlier Binance catalog observation."""

    model_config = ConfigDict(frozen=True)

    asset_uid: str
    unique_identifier: str
    binance_asset_id: uuid.UUID
    symbol: str
    name: str | None = None
    tradable: bool | None = None
    fractionable: bool | None = None


class BinanceInstrumentRegistrationPlan(BaseModel):
    binance_assets: list[BinanceAssetRecord]
    openfigi_unmatched_symbols: list[str] = Field(default_factory=list)
    missing_symbols_from_binance: list[str] = Field(default_factory=list)
    requested_symbol_aliases: dict[str, str] = Field(default_factory=dict)
    warnings_by_symbol: dict[str, str] = Field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        return {
            "binance_asset_count": len(self.binance_assets),
            "requested_symbols": [asset.symbol for asset in self.binance_assets],
            "missing_symbols_from_binance": self.missing_symbols_from_binance,
            "quote": QUOTE,
            "family": FAMILY,
            "warnings_by_symbol": self.warnings_by_symbol,
        }


class BinanceInstrumentRegistrationResolution(BaseModel):
    plan: BinanceInstrumentRegistrationPlan
    # ms-markets asset identity is a UUID (Asset.uid), serialized as a string. (Was integer
    # Asset.id under the old SDK — see migration doc D5.)
    existing_assets_by_symbol: dict[str, str]
    existing_assets_by_binance_id: dict[str, str]
    existing_off_catalog_assets_by_symbol: dict[str, RegisteredBinanceAssetReference] = Field(
        default_factory=dict
    )
    unresolved_symbols_from_binance: list[str] = Field(default_factory=list)
    missing_assets: list[BinanceAssetRecord]

    def summary(self) -> dict[str, Any]:
        return {
            "existing_assets_by_symbol": self.existing_assets_by_symbol,
            "existing_assets_by_binance_id": self.existing_assets_by_binance_id,
            "existing_off_catalog_assets_by_symbol": {
                symbol: reference.model_dump(mode="json")
                for symbol, reference in self.existing_off_catalog_assets_by_symbol.items()
            },
            "unresolved_symbols_from_binance": self.unresolved_symbols_from_binance,
            "missing_symbols_to_register": [asset.symbol for asset in self.missing_assets],
            "missing_binance_asset_ids_to_register": [
                str(asset.binance_asset_id) for asset in self.missing_assets
            ],
        }


def build_binance_instrument_trading_client(*, account_uid: str) -> TradingClient:
    """Build a Binance client from one registered account's stored keys."""
    from binance_connectors.account.services import (
        build_registered_account_client,
        get_account_registration,
    )

    registration = get_account_registration(account_uid)
    if registration is None:
        raise LookupError(f"Binance account registration {account_uid!s} does not exist.")
    return build_registered_account_client(registration)


def record(row):
    symbol = row["symbol"]
    return BinanceAssetRecord(
        binance_asset_id=instrument_id(symbol),
        symbol=symbol,
        name=row["baseAsset"] if FAMILY == "spot" else symbol,
        exchange="BINANCE",
        asset_class=INSTRUMENT_CLASS,
        status=row["status"],
        tradable=row["status"] == "TRADING",
        fractionable=True,
        shortable=FAMILY == "usdm",
        raw_payload=row,
    )


def read_binance_asset_record(trading_client, lookup_key):
    return read_binance_asset_records(trading_client, [lookup_key]).get(lookup_key)


def read_binance_asset_records(trading_client, lookup_keys):
    if not lookup_keys:
        return {}
    catalog = trading_client.catalog()
    return {key: record(catalog[key]) for key in set(lookup_keys) if key in catalog}


def build_binance_instrument_registration_plan(*, account_uid, symbols, timeout=30, progress=None):
    if not symbols:
        raise ValueError("Provide exact trading symbols.")
    _emit_registration_progress(
        progress, "resolve_account", "running", "Checking registered account."
    )
    client = build_binance_instrument_trading_client(account_uid=account_uid)
    client.timeout = timeout or 30
    _emit_registration_progress(progress, "resolve_account", "succeeded", "Resolved account.")
    _emit_registration_progress(
        progress, "load_binance_assets", "running", "Loading exchange information."
    )
    catalog = client.catalog()
    _emit_registration_progress(
        progress, "load_binance_assets", "succeeded", "Loaded exchange information."
    )
    requested = list(dict.fromkeys(s.strip().upper() for s in symbols))
    from .reference import reference_instruments

    references = reference_instruments(requested, timeout=client.timeout)
    found = [
        record(catalog[s]) if s in catalog else references[s]
        for s in requested
        if s in catalog or s in references
    ]
    missing = [s for s in requested if s not in catalog and s not in references]
    _emit_registration_progress(
        progress, "resolve_binance_identities", "succeeded", "Resolved market and pair."
    )
    _emit_registration_progress(
        progress, "enrich_openfigi_details", "skipped", "No equity enrichment."
    )
    return BinanceInstrumentRegistrationPlan(
        binance_assets=found,
        missing_symbols_from_binance=missing,
        warnings_by_symbol={
            s: "Reference only. Pricing, holdings and execution are unavailable."
            for s in references
        },
    )


def _query_existing_assets_by_binance_id(
    binance_asset_ids: Sequence[uuid.UUID | str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Return assets already registered under their canonical Binance UUID identifier.

    Two set-based reads: this project's details table for the requested Binance ids, and one
    batched Markets read for the Assets by canonical identifier plus the Assets those details
    point to (ms-markets ADR 0047); no statement joins ``AssetTable``.
    """
    if not binance_asset_ids:
        return {}

    from msm.api.base import operation_result_rows
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    from binance_connectors.assets.binance_asset_details import (
        BinanceAssetDetailsTable,
        build_binance_unique_identifier,
        normalize_binance_asset_id,
    )
    from binance_connectors.markets_api import assets_by_identifier, assets_by_uid
    from binance_connectors.runtime import start_markets_engine

    _ = timeout
    normalized_ids = sorted(
        {normalize_binance_asset_id(value) for value in binance_asset_ids},
        key=str,
    )
    identifiers_by_id = {
        str(binance_asset_id): build_binance_unique_identifier(binance_asset_id)
        for binance_asset_id in normalized_ids
    }
    ids_by_identifier = {
        identifier: binance_asset_id for binance_asset_id, identifier in identifiers_by_id.items()
    }
    # Reuse the application's complete runtime configuration. Long-lived API
    # processes attach that model graph once at startup, and SDK 8 correctly
    # rejects a later ``start_engine`` call with a narrower model selection.
    runtime = start_markets_engine()
    statement = select(
        BinanceAssetDetailsTable.asset_uid,
        BinanceAssetDetailsTable.binance_asset_id,
    ).where(BinanceAssetDetailsTable.binance_asset_id.in_(normalized_ids))
    operation = compile_markets_statement(
        statement,
        context=runtime.context,
        operation="select",
    )
    detail_rows = operation_result_rows(
        execute_markets_operation(operation, context=runtime.context)
    )
    detail_ids_by_asset_uid = {
        str(row["asset_uid"]): str(normalize_binance_asset_id(row["binance_asset_id"]))
        for row in detail_rows
    }
    assets = dict(assets_by_identifier(ids_by_identifier))
    found_uids = {str(asset.uid) for asset in assets.values()}
    assets_by_detail = assets_by_uid(
        uid for uid in detail_ids_by_asset_uid if uid not in found_uids
    )
    existing_assets: dict[str, Any] = {}
    for asset in [*assets.values(), *assets_by_detail.values()]:
        binance_asset_id = detail_ids_by_asset_uid.get(str(asset.uid))
        if binance_asset_id is not None:
            expected_identifier = identifiers_by_id.get(binance_asset_id)
            if expected_identifier is None:
                continue
            if asset.unique_identifier != expected_identifier:
                raise ValueError(
                    "Existing Binance detail identity disagrees with its parent Asset: "
                    f"Binance asset {binance_asset_id}, parent Asset {asset.uid!s}."
                )
        else:
            binance_asset_id = ids_by_identifier.get(asset.unique_identifier)
            if binance_asset_id is None:
                continue
        existing_assets[binance_asset_id] = asset
    return existing_assets


def _build_symbol_alias_candidates(symbol):
    return [symbol.strip().upper()]


def _query_registered_assets_by_symbols(
    symbols: Sequence[str],
    *,
    timeout: float | None = None,
) -> dict[str, RegisteredBinanceAssetReference]:
    """Resolve off-catalog symbols from previously registered Binance details in one query."""
    if not symbols:
        return {}

    from msm.api.base import operation_result_rows
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    from binance_connectors.assets.binance_asset_details import (
        BinanceAssetDetailsTable,
        build_binance_unique_identifier,
    )
    from binance_connectors.runtime import start_markets_engine

    _ = timeout
    requested_symbols = sorted({symbol.strip().upper() for symbol in symbols if symbol.strip()})
    candidate_symbols = sorted(
        {
            candidate
            for symbol in requested_symbols
            for candidate in _build_symbol_alias_candidates(symbol)
        }
    )
    runtime = start_markets_engine()
    # The canonical identifier is BINANCE::<binance_asset_id> by construction (ADR 0004), so this
    # reads this project's details table alone, without joining the Markets AssetTable.
    statement = select(
        BinanceAssetDetailsTable.asset_uid,
        BinanceAssetDetailsTable.binance_asset_id,
        BinanceAssetDetailsTable.symbol,
        BinanceAssetDetailsTable.name,
        BinanceAssetDetailsTable.tradable,
        BinanceAssetDetailsTable.fractionable,
    ).where(
        BinanceAssetDetailsTable.symbol.in_(candidate_symbols),
        BinanceAssetDetailsTable.asset_class == INSTRUMENT_CLASS,
    )
    operation = compile_markets_statement(
        statement,
        context=runtime.context,
        operation="select",
    )
    rows = operation_result_rows(execute_markets_operation(operation, context=runtime.context))
    references_by_symbol: dict[str, list[RegisteredBinanceAssetReference]] = {}
    for row in rows:
        binance_asset_id = uuid.UUID(str(row["binance_asset_id"]))
        expected_identifier = build_binance_unique_identifier(binance_asset_id)
        reference = RegisteredBinanceAssetReference(
            asset_uid=str(row["asset_uid"]),
            unique_identifier=expected_identifier,
            binance_asset_id=binance_asset_id,
            symbol=str(row["symbol"]),
            name=row.get("name"),
            tradable=row.get("tradable"),
            fractionable=row.get("fractionable"),
        )
        references_by_symbol.setdefault(reference.symbol, []).append(reference)

    resolved: dict[str, RegisteredBinanceAssetReference] = {}
    for requested_symbol in requested_symbols:
        exact_matches = references_by_symbol.get(requested_symbol, [])
        if len(exact_matches) == 1:
            resolved[requested_symbol] = exact_matches[0]
            continue
        alias_matches = [
            reference
            for candidate in _build_symbol_alias_candidates(requested_symbol)[1:]
            for reference in references_by_symbol.get(candidate, [])
        ]
        if not exact_matches and len(alias_matches) == 1:
            resolved[requested_symbol] = alias_matches[0]
    return resolved


def resolve_binance_instrument_registration_plan(
    plan: BinanceInstrumentRegistrationPlan,
    *,
    timeout: float | None = None,
    query_existing_assets_fn: Callable[..., dict[str, Any]] = _query_existing_assets_by_binance_id,
    query_registered_symbols_fn: Callable[
        ..., dict[str, RegisteredBinanceAssetReference]
    ] = _query_registered_assets_by_symbols,
) -> BinanceInstrumentRegistrationResolution:
    existing_assets = query_existing_assets_fn(
        [asset.binance_asset_id for asset in plan.binance_assets],
        timeout=timeout,
    )

    existing_assets_by_symbol: dict[str, str] = {}
    missing_assets: list[BinanceAssetRecord] = []

    for binance_asset in sorted(plan.binance_assets, key=lambda value: value.symbol):
        existing_asset = existing_assets.get(str(binance_asset.binance_asset_id))
        if existing_asset is None:
            missing_assets.append(binance_asset)
            continue
        existing_assets_by_symbol[binance_asset.symbol] = str(existing_asset.uid)

    existing_off_catalog_assets_by_symbol = query_registered_symbols_fn(
        plan.missing_symbols_from_binance,
        timeout=timeout,
    )
    unresolved_symbols = sorted(
        set(plan.missing_symbols_from_binance) - existing_off_catalog_assets_by_symbol.keys()
    )

    return BinanceInstrumentRegistrationResolution(
        plan=plan,
        existing_assets_by_symbol=existing_assets_by_symbol,
        existing_assets_by_binance_id={
            binance_asset_id: str(asset.uid) for binance_asset_id, asset in existing_assets.items()
        },
        existing_off_catalog_assets_by_symbol=existing_off_catalog_assets_by_symbol,
        unresolved_symbols_from_binance=unresolved_symbols,
        missing_assets=missing_assets,
    )


def _asset_type_registration_values(binance_asset: BinanceAssetRecord) -> dict[str, Any]:
    from binance_connectors.assets.binance_asset_details import asset_type_from_binance_class

    asset_type = asset_type_from_binance_class(binance_asset.asset_class)
    return {
        "asset_type": asset_type,
        "display_name": asset_type.replace("_", " ").title(),
        "description": (
            "Canonical ms-markets asset family derived from Binance "
            f"asset_class={binance_asset.asset_class!r}."
        ),
    }


def _trading_calendar(binance_asset: BinanceAssetRecord) -> str:
    from binance_connectors.assets.binance_asset_details import trading_calendar_from_binance_class

    return trading_calendar_from_binance_class(binance_asset.asset_class)


def ensure_trading_calendars(binance_assets: Iterable[BinanceAssetRecord]) -> list[str]:
    """Store the trading calendar of every asset class in ``binance_assets`` once (ADR 0026).

    A registration names each asset's calendar by ``unique_identifier``; ms-markets refuses a
    calendar that is not stored. One ``Calendar.filter`` for the calendars this process has not
    seen yet, none when it has seen them all, and one ``Calendar.create_from_pandas_calendar``
    for a missing one. Returns the calendars.
    """
    from binance_connectors.assets.calendars import ensure_trading_calendars_stored

    calendars = sorted({_trading_calendar(asset) for asset in binance_assets})
    ensure_trading_calendars_stored(calendars)
    return calendars


def _binance_detail_registration_values(
    binance_asset: BinanceAssetRecord,
    *,
    asset_uid: uuid.UUID | str,
    refreshed_at: dt.datetime,
) -> dict[str, Any]:
    return {
        "asset_uid": asset_uid,
        "binance_asset_id": binance_asset.binance_asset_id,
        "symbol": binance_asset.symbol,
        "name": binance_asset.name,
        "asset_class": binance_asset.asset_class,
        "exchange": binance_asset.exchange,
        "status": binance_asset.status,
        "tradable": binance_asset.tradable,
        "marginable": binance_asset.marginable,
        "shortable": binance_asset.shortable,
        "easy_to_borrow": binance_asset.easy_to_borrow,
        "fractionable": binance_asset.fractionable,
        # A compiled bulk upsert binds a Python list as a PostgreSQL array, which a JSON column
        # refuses ("Token ... is invalid"); JSON text is parsed into the JSON array instead.
        "attributes": json.dumps(list(binance_asset.attributes)),
        "raw_payload": binance_asset.raw_payload,
        "refreshed_at": refreshed_at,
    }


def _asset_snapshot_registration_values(
    binance_asset: BinanceAssetRecord,
    *,
    time_index: dt.datetime,
) -> dict[str, Any]:
    from binance_connectors.assets.binance_asset_details import build_binance_unique_identifier

    return {
        "time_index": time_index,
        "asset_identifier": build_binance_unique_identifier(binance_asset.binance_asset_id),
        "name": binance_asset.name or "",
        "ticker": binance_asset.symbol,
        "exchange_code": binance_asset.exchange or "",
        "asset_ticker_group_id": "",
    }


def account_registration_asset(binance_asset: BinanceAssetRecord) -> dict[str, Any]:
    """One held asset as ms-markets' account registration takes it (ADR 0051).

    Markets creates the asset with its type when it is missing, and writes the snapshot only when
    it differs from the asset's latest one; the connector never compares snapshots itself. It
    links the asset to its trading calendar when the asset has none (ms-markets ADR 0057); the
    caller stores the calendars first with ``ensure_trading_calendars``.
    """
    from binance_connectors.assets.binance_asset_details import build_binance_unique_identifier

    return {
        "unique_identifier": build_binance_unique_identifier(binance_asset.binance_asset_id),
        "asset_type": _asset_type_registration_values(binance_asset),
        "calendar_identifier": _trading_calendar(binance_asset),
        "snapshot": {
            "name": binance_asset.name or None,
            "ticker": binance_asset.symbol,
            "exchange_code": binance_asset.exchange or None,
        },
    }


def write_binance_asset_details(
    binance_assets: Sequence[BinanceAssetRecord],
    *,
    asset_uids_by_identifier: Mapping[str, Any],
) -> None:
    """Write this project's details row of each asset: one bulk upsert on its own table."""
    if not binance_assets:
        return

    from msm.bootstrap import resolve_runtime
    from msm.repositories.crud import bulk_upsert_model

    from binance_connectors.assets.binance_asset_details import (
        BinanceAssetDetailsTable,
        build_binance_unique_identifier,
    )

    refreshed_at = dt.datetime.now(tz=dt.UTC).replace(microsecond=0)
    runtime = resolve_runtime(
        models=[BinanceAssetDetailsTable],
        row_model_name="Binance asset registration batch",
    )
    bulk_upsert_model(
        runtime.context,
        model=BinanceAssetDetailsTable,
        values=[
            _binance_detail_registration_values(
                binance_asset,
                asset_uid=str(
                    asset_uids_by_identifier[
                        build_binance_unique_identifier(binance_asset.binance_asset_id)
                    ]
                ),
                refreshed_at=refreshed_at,
            )
            for binance_asset in binance_assets
        ],
        conflict_columns=("asset_uid",),
    )


def _register_binance_assets_batch(
    binance_assets: Sequence[BinanceAssetRecord],
) -> dict[str, str]:
    """Register one resolved asset batch with a fixed number of set-based operations.

    Asset types, Assets, OpenFIGI details and asset snapshots go to Markets as one bulk call each
    (``upsert_many`` / ``AssetSnapshots.publish``); this project's details are one bulk upsert on
    its own table. Each Asset payload names the trading calendar of its Binance class, so every
    asset of the batch, new or already registered, is linked to it (ms-markets ADR 0057).
    """
    if not binance_assets:
        return {}

    from msm.api.assets import Asset, AssetSnapshots, AssetType

    from binance_connectors.assets.binance_asset_details import build_binance_unique_identifier

    asset_type_values_by_key = {
        values["asset_type"]: values
        for values in (_asset_type_registration_values(asset) for asset in binance_assets)
    }
    AssetType.upsert_many(list(asset_type_values_by_key.values()))
    ensure_trading_calendars(binance_assets)

    asset_values = [
        {
            "unique_identifier": build_binance_unique_identifier(asset.binance_asset_id),
            "asset_type": _asset_type_registration_values(asset)["asset_type"],
            "calendar_identifier": _trading_calendar(asset),
        }
        for asset in binance_assets
    ]
    asset_rows = Asset.upsert_many(asset_values)
    asset_uids_by_identifier = {str(row.unique_identifier): str(row.uid) for row in asset_rows}
    expected_identifiers = {str(values["unique_identifier"]) for values in asset_values}
    missing_identifiers = sorted(expected_identifiers - asset_uids_by_identifier.keys())
    if missing_identifiers:
        raise RuntimeError(
            "Bulk Binance Asset upsert returned an incomplete result for: "
            + ", ".join(missing_identifiers)
        )

    snapshot_time = dt.datetime.now(tz=dt.UTC)
    snapshot_values = []
    assets_by_symbol: dict[str, str] = {}
    for binance_asset in binance_assets:
        identifier = build_binance_unique_identifier(binance_asset.binance_asset_id)
        asset_uid = asset_uids_by_identifier[identifier]
        assets_by_symbol[binance_asset.symbol] = asset_uid
        snapshot_values.append(
            _asset_snapshot_registration_values(
                binance_asset,
                time_index=snapshot_time,
            )
        )

    write_binance_asset_details(binance_assets, asset_uids_by_identifier=asset_uids_by_identifier)
    AssetSnapshots.publish(snapshot_values)
    return assets_by_symbol


def register_binance_instrument_assets(
    plan: BinanceInstrumentRegistrationPlan | None = None,
    *,
    timeout: float | None = None,
    registration_resolution: BinanceInstrumentRegistrationResolution | None = None,
) -> dict[str, dict[str, Any] | list[str]]:
    if registration_resolution is None:
        if plan is None:
            raise ValueError("Either plan or registration_resolution must be provided.")
        registration_resolution = resolve_binance_instrument_registration_plan(
            plan,
            timeout=timeout,
        )

    missing_from_binance = sorted(set(registration_resolution.unresolved_symbols_from_binance))
    if missing_from_binance:
        raise ValueError(
            "Registration cannot execute because Binance did not resolve these symbols: "
            + ", ".join(missing_from_binance)
            + ". No assets were written."
        )

    existing_assets = {
        symbol: asset_uid
        for symbol, asset_uid in registration_resolution.existing_assets_by_symbol.items()
    }
    existing_assets.update(
        {
            symbol: reference.asset_uid
            for symbol, reference in (
                registration_resolution.existing_off_catalog_assets_by_symbol.items()
            )
        }
    )
    created_assets: dict[str, str] = {}

    missing_symbols = {asset.symbol for asset in registration_resolution.missing_assets}
    assets_by_symbol = _register_binance_assets_batch(
        registration_resolution.plan.binance_assets,
    )
    assets_by_symbol.update(
        {
            symbol: reference.asset_uid
            for symbol, reference in (
                registration_resolution.existing_off_catalog_assets_by_symbol.items()
            )
        }
    )
    created_assets.update(
        {
            symbol: asset_uid
            for symbol, asset_uid in assets_by_symbol.items()
            if symbol in missing_symbols
        }
    )

    from binance_connectors.assets.binance_asset_details import build_binance_unique_identifier

    registered_assets = [
        {
            "symbol": record.symbol,
            "uid": assets_by_symbol[record.symbol],
            "unique_identifier": build_binance_unique_identifier(record.binance_asset_id),
            "binance_asset_id": str(record.binance_asset_id),
            "name": record.name,
            "tradable": record.tradable,
            "fractionable": record.fractionable,
        }
        for record in registration_resolution.plan.binance_assets
        if record.symbol in assets_by_symbol
    ]
    registered_assets.extend(
        {
            "symbol": symbol,
            "uid": reference.asset_uid,
            "unique_identifier": reference.unique_identifier,
            "binance_asset_id": str(reference.binance_asset_id),
            "name": reference.name,
            "tradable": reference.tradable,
            "fractionable": reference.fractionable,
        }
        for symbol, reference in (
            registration_resolution.existing_off_catalog_assets_by_symbol.items()
        )
    )
    return {
        "assets": assets_by_symbol,
        "registered_assets": sorted(registered_assets, key=lambda asset: asset["symbol"]),
        "existing_assets": existing_assets,
        "created_assets": created_assets,
        "openfigi_unmatched_symbols": (registration_resolution.plan.openfigi_unmatched_symbols),
        "not_registered_missing_binance_symbols": missing_from_binance,
        "warnings_by_symbol": registration_resolution.plan.warnings_by_symbol,
    }
