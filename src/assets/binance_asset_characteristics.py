from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any, ClassVar

from msm.api.base import operation_result_rows
from msm.base import (
    MarketsBase,
    markets_table_args,
)
from msm.models import AssetTable
from msm.repositories.base import MarketsRepositoryContext
from msm.repositories.crud import upsert_model
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON, Uuid

from ..metatables import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin
from ..settings import (
    BINANCE_COINM_FUTURES_MARKET_TYPE,
    BINANCE_COINM_FUTURES_VENUE,
    BINANCE_FUTURES_MARKET_TYPE,
    BINANCE_FUTURES_VENUE,
    BINANCE_MARKET_TYPE,
    BINANCE_VENUE,
)
from .msm_runtime import create_spot_markets_runtime

BINANCE_SPOT_ASSET_FAMILY = "spot"
BINANCE_USDM_FUTURES_ASSET_FAMILY = "usdm_futures"
BINANCE_COINM_FUTURES_ASSET_FAMILY = "coinm_futures"


class BinanceAssetCharacteristicsTable(
    ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, MarketsBase
):
    """Binance-owned asset details stored outside generic ms-markets tables."""

    __project_storage_concept__ = "asset_char"
    __markets_base_identifier__ = "BinanceAssetCharacteristics"
    __metatable_description__ = (
        "Binance-specific instrument identity, lifecycle, and trading attributes linked one-to-one "
        "to the canonical ms-markets asset record."
    )
    __table_args__ = markets_table_args(
        __markets_base_identifier__,
        Index(None, "asset_unique_identifier", unique=True),
        Index(None, "binance_symbol"),
        Index(None, "asset_kind"),
    )

    asset_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            f"{AssetTable.__table__.fullname}.uid",
            ondelete="CASCADE",
        ),
        primary_key=True,
        nullable=False,
        info={
            "label": "Asset UID",
            "description": "Canonical AssetTable.uid referenced by this Binance detail row.",
        },
    )
    asset_unique_identifier: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={
            "label": "Asset Identifier",
            "description": "Canonical AssetTable.unique_identifier.",
        },
    )
    asset_family: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={"label": "Asset Family", "description": "Binance market family for the instrument."},
    )
    venue: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        info={"label": "Venue", "description": "Canonical Binance venue identifier."},
    )
    market_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        info={"label": "Market Type", "description": "Binance API market type used for discovery."},
    )
    asset_kind: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={
            "label": "Asset Kind",
            "description": "Project classification of the Binance instrument.",
        },
    )
    binance_symbol: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={"label": "Binance Symbol", "description": "Native Binance exchange symbol."},
    )
    display_symbol: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={"label": "Display Symbol", "description": "Human-readable trading symbol."},
    )
    status: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        info={"label": "Status", "description": "Latest trading status reported by Binance."},
    )
    base_asset_unique_identifier: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        info={
            "label": "Base Asset",
            "description": "Canonical identifier of the instrument's base asset.",
        },
    )
    quote_asset_unique_identifier: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        info={
            "label": "Quote Asset",
            "description": "Canonical identifier of the instrument's quote asset.",
        },
    )
    margin_asset_unique_identifier: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        info={
            "label": "Margin Asset",
            "description": "Canonical identifier of the margin currency.",
        },
    )
    underlying_index_unique_identifier: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        info={
            "label": "Underlying Index",
            "description": "Canonical identifier of the underlying index.",
        },
    )
    futures_type: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={"label": "Futures Type", "description": "Project futures-family classification."},
    )
    pair: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={"label": "Pair", "description": "Binance pair code associated with the instrument."},
    )
    contract_type: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={"label": "Contract Type", "description": "Binance derivative contract type."},
    )
    maturity_code: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        info={
            "label": "Maturity Code",
            "description": "Exchange maturity code for dated contracts.",
        },
    )
    delivery_date: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={"label": "Delivery Date", "description": "UTC delivery or expiry timestamp."},
    )
    onboard_date: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={
            "label": "Onboard Date",
            "description": "UTC timestamp when Binance listed the instrument.",
        },
    )
    underlying_type: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={
            "label": "Underlying Type",
            "description": "Binance classification of the underlying.",
        },
    )
    underlying_sub_type: Mapped[list[str] | None] = mapped_column(
        JSON,
        nullable=True,
        info={
            "label": "Underlying Subtypes",
            "description": "Binance underlying subtype classifications.",
        },
    )
    contract_size: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={
            "label": "Contract Size",
            "description": "Exchange contract-size value preserved as text.",
        },
    )
    quantity_step: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={
            "label": "Quantity Step",
            "description": (
                "Persisted exchange quantity increment used for deterministic execution."
            ),
        },
    )
    execution_terms_revision: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={
            "label": "Execution Terms Revision",
            "description": ("SHA-256 revision of normalized instrument execution semantics."),
        },
    )
    spot_reference_unique_identifier: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        info={
            "label": "Spot Reference",
            "description": "Canonical identifier of the related spot instrument.",
        },
    )
    is_spot_trading_allowed: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Spot Trading Allowed",
            "description": "Whether Binance reports spot trading as allowed.",
        },
    )
    is_margin_trading_allowed: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Margin Trading Allowed",
            "description": "Whether Binance reports margin trading as allowed.",
        },
    )
    source_retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={
            "label": "Source Retrieved At",
            "description": "UTC timestamp when the source payload was retrieved.",
        },
    )
    last_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={
            "label": "Last Seen At",
            "description": "UTC timestamp of the most recent successful discovery.",
        },
    )


class BinanceAssetCharacteristics(BaseModel):
    """Typed Binance-specific sidecar row keyed 1:1 to an asset UID."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    __table__: ClassVar[type[BinanceAssetCharacteristicsTable]] = BinanceAssetCharacteristicsTable
    __upsert_keys__: ClassVar[tuple[str, ...]] = ("asset_uid",)

    uid: uuid.UUID = Field(validation_alias=AliasChoices("uid", "asset_uid"))
    asset_uid: uuid.UUID
    asset_unique_identifier: str
    asset_family: str
    venue: str
    market_type: str
    asset_kind: str
    binance_symbol: str | None = None
    display_symbol: str | None = None
    status: str | None = None
    base_asset_unique_identifier: str | None = None
    quote_asset_unique_identifier: str | None = None
    margin_asset_unique_identifier: str | None = None
    underlying_index_unique_identifier: str | None = None
    futures_type: str | None = None
    pair: str | None = None
    contract_type: str | None = None
    maturity_code: str | None = None
    delivery_date: dt.datetime | None = None
    onboard_date: dt.datetime | None = None
    underlying_type: str | None = None
    underlying_sub_type: list[str] | None = None
    contract_size: str | None = None
    quantity_step: str | None = None
    execution_terms_revision: str | None = None
    spot_reference_unique_identifier: str | None = None
    is_spot_trading_allowed: bool | None = None
    is_margin_trading_allowed: bool | None = None
    source_retrieved_at: dt.datetime
    last_seen_at: dt.datetime


class BinanceSpotAssetCharacteristicsLookup(BaseModel):
    """Lookup maps for Binance spot sidecar rows by registered asset identity."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    by_asset_uid: dict[uuid.UUID, BinanceAssetCharacteristics] = Field(default_factory=dict)
    by_asset_unique_identifier: dict[str, BinanceAssetCharacteristics] = Field(default_factory=dict)


class BinanceAssetCharacteristicsLookup(BaseModel):
    """Lookup maps for Binance sidecar rows by registered asset identity."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    by_asset_unique_identifier: dict[str, BinanceAssetCharacteristics] = Field(default_factory=dict)


def _normalize_timestamp(value: dt.datetime | None) -> dt.datetime:
    resolved = value or dt.datetime.now(dt.timezone.utc)
    if resolved.tzinfo is None:
        return resolved.replace(tzinfo=dt.timezone.utc)
    return resolved.astimezone(dt.timezone.utc)


def _coerce_uuid(value: uuid.UUID | str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def ensure_binance_asset_characteristics_context(
    *,
    spot_runtime: Any | None = None,
    futures_runtime: Any | None = None,
    markets_runtime: Any | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> MarketsRepositoryContext:
    """Return a markets repository context that can read/write the ``BinanceAssetCharacteristics`` table.

    ms-markets >= 0.0.44 resolves a model's MetaTable from the **bound class**
    (``get_meta_table_uid`` / ``get_meta_table``), which ``start_engine`` sets when the model is
    attached — the old ``runtime.target_meta_table_uid_by_fullname`` mapping no longer exists. The
    spot/futures runtime model sets attach ``BinanceAssetCharacteristicsTable``
    (see :func:`assets.msm_runtime._spot_markets_models`), so the table is bound and its CRUD resolves
    through the runtime's own context — we just return that context.
    """

    runtime = markets_runtime or spot_runtime or futures_runtime
    if runtime is None:
        try:
            from msm.bootstrap import get_runtime

            runtime = get_runtime()
        except RuntimeError:
            runtime = create_spot_markets_runtime(timeout=timeout)
    context = getattr(runtime, "context", None)
    if context is None:
        raise RuntimeError(
            "Markets runtime did not expose a repository context for BinanceAssetCharacteristics."
        )
    if BinanceAssetCharacteristicsTable.get_meta_table_uid() in (None, ""):
        raise RuntimeError(
            "BinanceAssetCharacteristics MetaTable is not registered/attached — migrate the project "
            "tables first, e.g.\n"
            "  binance-connectors migrations revision --table BinanceAssetCharacteristics "
            '--name "asset characteristics"\n'
            "  mainsequence migrations upgrade head --provider src.migrations:migration"
        )
    return context


def _load_msm_query_helpers() -> tuple[Any, Any]:
    from msm.api.base import operation_result_rows
    from msm.repositories.crud import search_model

    return operation_result_rows, search_model


def _search_spot_characteristics_rows(
    *,
    context: MarketsRepositoryContext,
    in_filters: dict[str, list[Any]],
) -> list[BinanceAssetCharacteristics]:
    if not in_filters:
        return []

    query_sizes = [len(values) for values in in_filters.values() if values]
    if not query_sizes:
        return []

    operation_result_rows, search_model = _load_msm_query_helpers()
    result = search_model(
        context,
        model=BinanceAssetCharacteristicsTable,
        filters={
            "asset_family": BINANCE_SPOT_ASSET_FAMILY,
            "asset_kind": "spot",
        },
        in_filters=in_filters,
        limit=max(500, max(query_sizes)),
    )
    return [
        BinanceAssetCharacteristics.model_validate(row) for row in operation_result_rows(result)
    ]


def _build_spot_characteristics_lookup(
    rows: list[BinanceAssetCharacteristics],
) -> BinanceSpotAssetCharacteristicsLookup:
    rows_by_pair: dict[tuple[uuid.UUID, str], BinanceAssetCharacteristics] = {}
    for row in rows:
        pair = (_coerce_uuid(row.asset_uid), row.asset_unique_identifier)
        rows_by_pair.setdefault(pair, row)

    by_asset_uid: dict[uuid.UUID, BinanceAssetCharacteristics] = {}
    duplicate_asset_uids: set[str] = set()
    by_asset_unique_identifier: dict[str, BinanceAssetCharacteristics] = {}
    duplicate_unique_identifiers: set[str] = set()

    for row in rows_by_pair.values():
        asset_uid = _coerce_uuid(row.asset_uid)
        existing_by_uid = by_asset_uid.get(asset_uid)
        if (
            existing_by_uid is not None
            and existing_by_uid.asset_unique_identifier != row.asset_unique_identifier
        ):
            duplicate_asset_uids.add(str(asset_uid))
        else:
            by_asset_uid[asset_uid] = row

        existing_by_unique_identifier = by_asset_unique_identifier.get(row.asset_unique_identifier)
        if (
            existing_by_unique_identifier is not None
            and _coerce_uuid(existing_by_unique_identifier.asset_uid) != asset_uid
        ):
            duplicate_unique_identifiers.add(row.asset_unique_identifier)
        else:
            by_asset_unique_identifier[row.asset_unique_identifier] = row

    if duplicate_asset_uids:
        raise LookupError(
            "Multiple BinanceAssetCharacteristics rows matched migrated spot asset_uid values: "
            f"{sorted(duplicate_asset_uids)!r}."
        )
    if duplicate_unique_identifiers:
        raise LookupError(
            "Multiple BinanceAssetCharacteristics rows matched migrated spot asset_unique_identifier values: "
            f"{sorted(duplicate_unique_identifiers)!r}."
        )

    return BinanceSpotAssetCharacteristicsLookup(
        by_asset_uid=by_asset_uid,
        by_asset_unique_identifier=by_asset_unique_identifier,
    )


def _build_characteristics_lookup(
    rows: list[BinanceAssetCharacteristics],
) -> BinanceAssetCharacteristicsLookup:
    by_asset_unique_identifier: dict[str, BinanceAssetCharacteristics] = {}
    duplicate_unique_identifiers: set[str] = set()

    for row in rows:
        existing = by_asset_unique_identifier.get(row.asset_unique_identifier)
        if existing is not None and _coerce_uuid(existing.asset_uid) != _coerce_uuid(row.asset_uid):
            duplicate_unique_identifiers.add(row.asset_unique_identifier)
        else:
            by_asset_unique_identifier[row.asset_unique_identifier] = row

    if duplicate_unique_identifiers:
        raise LookupError(
            "Multiple BinanceAssetCharacteristics rows matched asset_unique_identifier values: "
            f"{sorted(duplicate_unique_identifiers)!r}."
        )

    return BinanceAssetCharacteristicsLookup(by_asset_unique_identifier=by_asset_unique_identifier)


def load_binance_asset_characteristics_lookup(
    *,
    asset_unique_identifiers: list[str] | None = None,
    markets_runtime: Any | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> BinanceAssetCharacteristicsLookup:
    """Load Binance sidecar rows for any Binance asset family.

    This intentionally does not filter to spot assets. Portfolio construction may receive spot
    pairs, USD-M futures, or other tradable Binance assets, but all of them expose the same
    base/quote asset properties in ``BinanceAssetCharacteristics``.
    """

    normalized_unique_identifiers = sorted(
        {
            str(asset_unique_identifier)
            for asset_unique_identifier in asset_unique_identifiers or []
            if str(asset_unique_identifier)
        }
    )
    if not normalized_unique_identifiers:
        return BinanceAssetCharacteristicsLookup()

    context = ensure_binance_asset_characteristics_context(
        markets_runtime=markets_runtime,
        timeout=timeout,
    )
    operation_result_rows, search_model = _load_msm_query_helpers()
    result = search_model(
        context,
        model=BinanceAssetCharacteristicsTable,
        filters={},
        in_filters={"asset_unique_identifier": normalized_unique_identifiers},
        limit=max(500, len(normalized_unique_identifiers)),
    )
    rows = [
        BinanceAssetCharacteristics.model_validate(row) for row in operation_result_rows(result)
    ]
    return _build_characteristics_lookup(rows)


def load_binance_asset_characteristics_by_binance_symbol(
    *,
    binance_symbols: list[str],
    asset_family: str | None = None,
    asset_kind: str | None = None,
    venue: str | None = None,
    market_type: str | None = None,
    markets_runtime: Any | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> dict[str, BinanceAssetCharacteristics]:
    normalized_symbols = sorted(
        {str(symbol).strip().upper() for symbol in binance_symbols if str(symbol).strip()}
    )
    if not normalized_symbols:
        return {}

    context = ensure_binance_asset_characteristics_context(
        markets_runtime=markets_runtime,
        timeout=timeout,
    )
    filters = {
        key: value
        for key, value in {
            "asset_family": asset_family,
            "asset_kind": asset_kind,
            "venue": venue,
            "market_type": market_type,
        }.items()
        if value is not None
    }
    operation_result_rows, search_model = _load_msm_query_helpers()
    result = search_model(
        context,
        model=BinanceAssetCharacteristicsTable,
        filters=filters,
        in_filters={"binance_symbol": normalized_symbols},
        limit=max(500, len(normalized_symbols)),
    )
    rows = [
        BinanceAssetCharacteristics.model_validate(row) for row in operation_result_rows(result)
    ]
    rows_by_symbol: dict[str, BinanceAssetCharacteristics] = {}
    duplicates: set[str] = set()
    for row in rows:
        symbol = str(row.binance_symbol or "").upper()
        if not symbol:
            continue
        existing = rows_by_symbol.get(symbol)
        if existing is not None and existing.asset_unique_identifier != row.asset_unique_identifier:
            duplicates.add(symbol)
        else:
            rows_by_symbol[symbol] = row
    if duplicates:
        raise LookupError(
            "Multiple BinanceAssetCharacteristics rows matched binance_symbol values: "
            f"{sorted(duplicates)!r}."
        )
    return rows_by_symbol


def load_binance_spot_asset_characteristics_lookup(
    *,
    asset_uids: list[uuid.UUID | str] | None = None,
    asset_unique_identifiers: list[str] | None = None,
    spot_runtime: Any | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> BinanceSpotAssetCharacteristicsLookup:
    normalized_asset_uids = sorted(
        {_coerce_uuid(asset_uid) for asset_uid in asset_uids or []},
        key=str,
    )
    normalized_unique_identifiers = sorted(
        {
            str(asset_unique_identifier)
            for asset_unique_identifier in asset_unique_identifiers or []
            if str(asset_unique_identifier)
        }
    )
    if not normalized_asset_uids and not normalized_unique_identifiers:
        return BinanceSpotAssetCharacteristicsLookup()

    context = ensure_binance_asset_characteristics_context(
        spot_runtime=spot_runtime,
        timeout=timeout,
    )
    rows: list[BinanceAssetCharacteristics] = []
    if normalized_asset_uids:
        rows.extend(
            _search_spot_characteristics_rows(
                context=context,
                in_filters={"asset_uid": normalized_asset_uids},
            )
        )
    if normalized_unique_identifiers:
        rows.extend(
            _search_spot_characteristics_rows(
                context=context,
                in_filters={"asset_unique_identifier": normalized_unique_identifiers},
            )
        )
    return _build_spot_characteristics_lookup(rows)


def resolve_binance_spot_asset_characteristics_by_identity(
    *,
    asset_uid: uuid.UUID | str | None = None,
    asset_unique_identifier: str | None = None,
    lookup: BinanceSpotAssetCharacteristicsLookup | None = None,
    spot_runtime: Any | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> BinanceAssetCharacteristics:
    if asset_uid is None and not asset_unique_identifier:
        raise ValueError(
            "Binance spot asset characteristics resolution requires asset_uid, "
            "asset_unique_identifier, or both."
        )

    resolved_lookup = lookup or load_binance_spot_asset_characteristics_lookup(
        asset_uids=[asset_uid] if asset_uid is not None else None,
        asset_unique_identifiers=(
            [asset_unique_identifier] if asset_unique_identifier is not None else None
        ),
        spot_runtime=spot_runtime,
        timeout=timeout,
    )

    row_by_uid: BinanceAssetCharacteristics | None = None
    if asset_uid is not None:
        row_by_uid = resolved_lookup.by_asset_uid.get(_coerce_uuid(asset_uid))

    row_by_unique_identifier: BinanceAssetCharacteristics | None = None
    if asset_unique_identifier is not None:
        row_by_unique_identifier = resolved_lookup.by_asset_unique_identifier.get(
            asset_unique_identifier
        )

    if row_by_uid is None and row_by_unique_identifier is None:
        raise ValueError(
            "Missing BinanceAssetCharacteristics row for migrated spot asset identity: "
            f"asset_uid={asset_uid!r}, asset_unique_identifier={asset_unique_identifier!r}."
        )

    if (
        row_by_uid is not None
        and row_by_unique_identifier is not None
        and row_by_uid != row_by_unique_identifier
    ):
        raise ValueError(
            "Conflicting BinanceAssetCharacteristics rows matched migrated spot asset identity: "
            f"asset_uid={asset_uid!r}, asset_unique_identifier={asset_unique_identifier!r}."
        )

    resolved_row = row_by_uid or row_by_unique_identifier
    assert resolved_row is not None

    if asset_uid is not None and _coerce_uuid(resolved_row.asset_uid) != _coerce_uuid(asset_uid):
        raise ValueError(
            "Resolved BinanceAssetCharacteristics row does not match requested asset_uid "
            f"{asset_uid!r}: {resolved_row.model_dump()!r}."
        )
    if (
        asset_unique_identifier is not None
        and resolved_row.asset_unique_identifier != asset_unique_identifier
    ):
        raise ValueError(
            "Resolved BinanceAssetCharacteristics row does not match requested "
            f"asset_unique_identifier {asset_unique_identifier!r}: "
            f"{resolved_row.model_dump()!r}."
        )

    return resolved_row


def _upsert_characteristics_row(
    *,
    context: MarketsRepositoryContext,
    values: Mapping[str, Any],
) -> BinanceAssetCharacteristics:
    result = upsert_model(
        context,
        model=BinanceAssetCharacteristicsTable,
        values=dict(values),
        conflict_columns=BinanceAssetCharacteristics.__upsert_keys__,
    )
    rows = operation_result_rows(result)
    if not rows:
        raise LookupError(
            "BinanceAssetCharacteristics upsert did not return a row for "
            f"{values.get('asset_unique_identifier')!r}."
        )
    return BinanceAssetCharacteristics.model_validate(rows[0])


def write_binance_spot_asset_characteristics(
    *,
    plan: Any,
    currencies_by_unique_identifier: Mapping[str, Any],
    spot_pairs_by_unique_identifier: Mapping[str, Any],
    spot_runtime: Any | None = None,
    source_retrieved_at: dt.datetime | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> dict[str, BinanceAssetCharacteristics]:
    context = ensure_binance_asset_characteristics_context(
        spot_runtime=spot_runtime,
        timeout=timeout,
    )
    observed_at = _normalize_timestamp(source_retrieved_at or getattr(plan, "generated_at", None))
    written_rows: dict[str, BinanceAssetCharacteristics] = {}

    for currency in plan.currencies:
        asset = currencies_by_unique_identifier[currency.unique_identifier]
        row = _upsert_characteristics_row(
            context=context,
            values={
                "asset_uid": asset.uid,
                "asset_unique_identifier": currency.unique_identifier,
                "asset_family": BINANCE_SPOT_ASSET_FAMILY,
                "venue": BINANCE_VENUE,
                "market_type": BINANCE_MARKET_TYPE,
                "asset_kind": "currency",
                "binance_symbol": None,
                "display_symbol": currency.asset_symbol,
                "status": None,
                "base_asset_unique_identifier": None,
                "quote_asset_unique_identifier": None,
                "is_spot_trading_allowed": None,
                "is_margin_trading_allowed": None,
                "source_retrieved_at": observed_at,
                "last_seen_at": observed_at,
            },
        )
        written_rows[row.asset_unique_identifier] = row

    for spot_pair in plan.spot_pairs:
        asset = spot_pairs_by_unique_identifier[spot_pair.unique_identifier]
        row = _upsert_characteristics_row(
            context=context,
            values={
                "asset_uid": asset.uid,
                "asset_unique_identifier": spot_pair.unique_identifier,
                "asset_family": BINANCE_SPOT_ASSET_FAMILY,
                "venue": BINANCE_VENUE,
                "market_type": BINANCE_MARKET_TYPE,
                "asset_kind": "spot",
                "binance_symbol": spot_pair.symbol,
                "display_symbol": f"{spot_pair.base_asset_symbol}/{spot_pair.quote_asset_symbol}",
                "status": spot_pair.status,
                "base_asset_unique_identifier": spot_pair.base_asset_unique_identifier,
                "quote_asset_unique_identifier": spot_pair.quote_asset_unique_identifier,
                "is_spot_trading_allowed": spot_pair.is_spot_trading_allowed,
                "is_margin_trading_allowed": spot_pair.is_margin_trading_allowed,
                "source_retrieved_at": observed_at,
                "last_seen_at": observed_at,
            },
        )
        written_rows[row.asset_unique_identifier] = row

    return written_rows


def _contracts_from_futures_plan(plan: Any) -> list[Any]:
    contracts: list[Any] = []
    contracts.extend(getattr(plan, "perpetuals", []) or [])
    contracts.extend(getattr(plan, "delivery_futures", []) or [])
    return contracts


def _futures_asset_family(plan: Any) -> str:
    from ..settings import BINANCE_COINM_FUTURES_TYPE, BINANCE_FUTURES_TYPE

    futures_type = getattr(plan, "futures_type", None)
    if futures_type == BINANCE_FUTURES_TYPE:
        return BINANCE_USDM_FUTURES_ASSET_FAMILY
    if futures_type == BINANCE_COINM_FUTURES_TYPE:
        return BINANCE_COINM_FUTURES_ASSET_FAMILY
    raise ValueError(f"Unsupported Binance futures_type for sidecar write: {futures_type!r}.")


def _enum_or_raw_value(value: Any) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value))


def _characteristics_snapshot_symbol(
    characteristics: BinanceAssetCharacteristics,
) -> str:
    symbol = (
        characteristics.binance_symbol
        or characteristics.display_symbol
        or characteristics.asset_unique_identifier.split("__", maxsplit=1)[0]
    )
    return symbol.replace("/", "").upper()


def build_current_snapshot_from_binance_characteristics(
    characteristics: BinanceAssetCharacteristics,
) -> SimpleNamespace:
    """Build the legacy ``current_snapshot`` shape from the migrated Binance sidecar row."""

    symbol = _characteristics_snapshot_symbol(characteristics)
    venue_specific_properties = {
        "venue": characteristics.venue,
        "market_type": characteristics.market_type,
        "asset_family": characteristics.asset_family,
        "asset_kind": characteristics.asset_kind,
        "binance_symbol": characteristics.binance_symbol,
        "display_symbol": characteristics.display_symbol,
        "status": characteristics.status,
        "base_asset": characteristics.base_asset_unique_identifier,
        "quote_asset": characteristics.quote_asset_unique_identifier,
        "margin_asset": characteristics.margin_asset_unique_identifier,
        "underlying_index": characteristics.underlying_index_unique_identifier,
        "futures_type": characteristics.futures_type,
        "pair": characteristics.pair,
        "contract_type": characteristics.contract_type,
        "maturity_code": characteristics.maturity_code,
        "contract_size": characteristics.contract_size,
        "quantity_step": getattr(characteristics, "quantity_step", None),
        "execution_terms_revision": getattr(
            characteristics,
            "execution_terms_revision",
            None,
        ),
        "spot_reference_unique_identifier": (characteristics.spot_reference_unique_identifier),
        "is_spot_trading_allowed": characteristics.is_spot_trading_allowed,
        "is_margin_trading_allowed": characteristics.is_margin_trading_allowed,
    }
    return SimpleNamespace(
        name=symbol,
        ticker=symbol,
        exchange_code=characteristics.venue,
        asset_ticker_group_id=symbol[:12],
        venue_specific_properties={
            key: value for key, value in venue_specific_properties.items() if value is not None
        },
    )


def attach_current_snapshot_from_binance_characteristics(
    asset: Any,
    characteristics: BinanceAssetCharacteristics,
) -> Any:
    snapshot = build_current_snapshot_from_binance_characteristics(characteristics)
    if isinstance(asset, dict):
        asset["current_snapshot"] = snapshot
        return asset
    try:
        setattr(asset, "current_snapshot", snapshot)
    except Exception:
        object.__setattr__(asset, "current_snapshot", snapshot)
    return asset


def _futures_contract_asset_kind(contract: Any) -> str:
    pricing_configuration = getattr(contract, "pricing_configuration", None)
    asset_kind = getattr(pricing_configuration, "asset_kind", None)
    resolved = _enum_or_raw_value(asset_kind)
    if not resolved:
        raise ValueError(
            "Binance futures sidecar write requires pricing_configuration.asset_kind "
            f"for {getattr(contract, 'unique_identifier', '<unknown>')!r}."
        )
    return resolved


def _futures_contract_status(contract: Any) -> str | None:
    return getattr(contract, "status", None) or getattr(contract, "contract_status", None)


def _futures_contract_display_symbol(contract: Any) -> str:
    display_symbol = f"{contract.base_asset_symbol}/{contract.quote_asset_symbol}"
    maturity_code = getattr(contract, "maturity_code", None)
    if maturity_code:
        return f"{display_symbol}_{maturity_code}"
    return display_symbol


def _futures_type(plan: Any) -> str | None:
    return getattr(plan, "futures_type", None)


def _futures_venue_and_market_type(asset_family: str) -> tuple[str, str]:
    if asset_family == BINANCE_COINM_FUTURES_ASSET_FAMILY:
        return BINANCE_COINM_FUTURES_VENUE, BINANCE_COINM_FUTURES_MARKET_TYPE
    return BINANCE_FUTURES_VENUE, BINANCE_FUTURES_MARKET_TYPE


def write_binance_futures_asset_characteristics(
    *,
    plan: Any,
    futures_by_unique_identifier: Mapping[str, Any],
    futures_runtime: Any | None = None,
    source_retrieved_at: dt.datetime | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> dict[str, BinanceAssetCharacteristics]:
    from .binance_futures_msm import (
        build_binance_underlying_index_unique_identifier,
        shared_currency_reference_unique_identifier,
    )

    context = ensure_binance_asset_characteristics_context(
        futures_runtime=futures_runtime,
        timeout=timeout,
    )
    observed_at = _normalize_timestamp(source_retrieved_at or getattr(plan, "generated_at", None))
    asset_family = _futures_asset_family(plan)
    venue, market_type = _futures_venue_and_market_type(asset_family)
    futures_type = _futures_type(plan)
    written_rows: dict[str, BinanceAssetCharacteristics] = {}

    for contract in _contracts_from_futures_plan(plan):
        asset = futures_by_unique_identifier[contract.unique_identifier]
        base_symbol = contract.base_asset_symbol.upper()
        quote_symbol = contract.quote_asset_symbol.upper()
        margin_symbol = contract.margin_asset_symbol.upper()
        row = _upsert_characteristics_row(
            context=context,
            values={
                "asset_uid": asset.uid,
                "asset_unique_identifier": contract.unique_identifier,
                "asset_family": asset_family,
                "venue": venue,
                "market_type": market_type,
                "asset_kind": _futures_contract_asset_kind(contract),
                "binance_symbol": contract.symbol,
                "display_symbol": _futures_contract_display_symbol(contract),
                "status": _futures_contract_status(contract),
                "base_asset_unique_identifier": shared_currency_reference_unique_identifier(
                    base_symbol
                ),
                "quote_asset_unique_identifier": shared_currency_reference_unique_identifier(
                    quote_symbol
                ),
                "margin_asset_unique_identifier": shared_currency_reference_unique_identifier(
                    margin_symbol
                ),
                "underlying_index_unique_identifier": (
                    build_binance_underlying_index_unique_identifier(
                        base_symbol,
                        quote_symbol,
                    )
                ),
                "futures_type": futures_type,
                "pair": getattr(contract, "pair", None),
                "contract_type": getattr(contract, "contract_type", None),
                "maturity_code": getattr(contract, "maturity_code", None),
                "delivery_date": getattr(contract, "delivery_date", None),
                "onboard_date": getattr(contract, "onboard_date", None),
                "underlying_type": getattr(contract, "underlying_type", None),
                "underlying_sub_type": getattr(contract, "underlying_sub_type", None),
                "contract_size": (
                    str(getattr(contract, "contract_size"))
                    if getattr(contract, "contract_size", None) is not None
                    else None
                ),
                "quantity_step": (
                    str(getattr(contract, "quantity_step"))
                    if getattr(contract, "quantity_step", None) is not None
                    else None
                ),
                "execution_terms_revision": getattr(
                    contract,
                    "execution_terms_revision",
                    None,
                ),
                "spot_reference_unique_identifier": getattr(
                    contract,
                    "spot_reference_unique_identifier",
                    None,
                ),
                "is_spot_trading_allowed": None,
                "is_margin_trading_allowed": None,
                "source_retrieved_at": observed_at,
                "last_seen_at": observed_at,
            },
        )
        written_rows[row.asset_unique_identifier] = row

    return written_rows


__all__ = [
    "BINANCE_SPOT_ASSET_FAMILY",
    "BINANCE_COINM_FUTURES_ASSET_FAMILY",
    "BINANCE_USDM_FUTURES_ASSET_FAMILY",
    "BinanceAssetCharacteristics",
    "BinanceAssetCharacteristicsLookup",
    "BinanceSpotAssetCharacteristicsLookup",
    "BinanceAssetCharacteristicsTable",
    "attach_current_snapshot_from_binance_characteristics",
    "build_current_snapshot_from_binance_characteristics",
    "ensure_binance_asset_characteristics_context",
    "load_binance_asset_characteristics_by_binance_symbol",
    "load_binance_asset_characteristics_lookup",
    "load_binance_spot_asset_characteristics_lookup",
    "resolve_binance_spot_asset_characteristics_by_identity",
    "write_binance_futures_asset_characteristics",
    "write_binance_spot_asset_characteristics",
]
