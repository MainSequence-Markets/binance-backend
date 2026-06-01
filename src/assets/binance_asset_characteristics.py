from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from typing import Any, ClassVar

from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON
from sqlalchemy.types import Uuid

from mainsequence.client.exceptions import ConflictError
from mainsequence.client.models_metatables import MetaTable
from msm.api.base import operation_result_rows
from msm.base import (
    MarketsBase,
    MarketsMetaTableMixin,
    markets_index_name,
    markets_postgres_identifier,
    markets_table_args,
)
from msm.models import AssetTable
from msm.repositories.base import MarketsRepositoryContext
from msm.repositories.crud import upsert_model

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


def markets_fk_name(source_identifier: str, target_identifier: str, *columns: str) -> str:
    """Build a stable Postgres-safe foreign-key constraint name.

    ``msm.base.markets_fk_name`` was removed (ms-markets now declares foreign keys with
    ``MetaTableForeignKey``). This sidecar still uses a raw SQLAlchemy ``ForeignKey``, so it keeps
    the original name format locally by reusing the same ``markets_postgres_identifier`` builder the
    removed helper wrapped.
    """

    return markets_postgres_identifier(
        "mainsequence_markets",
        source_identifier,
        target_identifier,
        *columns,
        suffix="fkey",
    )


class BinanceAssetCharacteristicsTable(MarketsMetaTableMixin, MarketsBase):
    """Binance-owned asset details stored outside generic ms-markets tables."""

    __metatable_identifier__ = "BinanceAssetCharacteristics"
    __table_args__ = markets_table_args(
        __metatable_identifier__,
        Index(
            markets_index_name(
                __metatable_identifier__,
                "asset_unique_identifier",
                unique=True,
            ),
            "asset_unique_identifier",
            unique=True,
        ),
        Index(
            markets_index_name(__metatable_identifier__, "binance_symbol"),
            "binance_symbol",
        ),
        Index(
            markets_index_name(__metatable_identifier__, "asset_kind"),
            "asset_kind",
        ),
    )

    asset_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            f"{AssetTable.__table__.fullname}.uid",
            name=markets_fk_name(__metatable_identifier__, "Asset", "asset_uid"),
            ondelete="CASCADE",
        ),
        primary_key=True,
        nullable=False,
    )
    asset_unique_identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    asset_family: Mapped[str] = mapped_column(String(32), nullable=False)
    venue: Mapped[str] = mapped_column(String(64), nullable=False)
    market_type: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    binance_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    display_symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    base_asset_unique_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    quote_asset_unique_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    margin_asset_unique_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    underlying_index_unique_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    futures_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pair: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contract_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    maturity_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    delivery_date: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    onboard_date: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    underlying_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    underlying_sub_type: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    contract_size: Mapped[str | None] = mapped_column(String(64), nullable=True)
    spot_reference_unique_identifier: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    is_spot_trading_allowed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_margin_trading_allowed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    source_retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    last_seen_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )


class BinanceAssetCharacteristics(BaseModel):
    """Typed Binance-specific sidecar row keyed 1:1 to an asset UID."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    __table__: ClassVar[type[BinanceAssetCharacteristicsTable]] = (
        BinanceAssetCharacteristicsTable
    )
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
    spot_reference_unique_identifier: str | None = None
    is_spot_trading_allowed: bool | None = None
    is_margin_trading_allowed: bool | None = None
    source_retrieved_at: dt.datetime
    last_seen_at: dt.datetime


class BinanceSpotAssetCharacteristicsLookup(BaseModel):
    """Lookup maps for Binance spot sidecar rows by registered asset identity."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    by_asset_uid: dict[uuid.UUID, BinanceAssetCharacteristics] = Field(
        default_factory=dict
    )
    by_asset_unique_identifier: dict[str, BinanceAssetCharacteristics] = Field(
        default_factory=dict
    )


def _normalize_timestamp(value: dt.datetime | None) -> dt.datetime:
    resolved = value or dt.datetime.now(dt.timezone.utc)
    if resolved.tzinfo is None:
        return resolved.replace(tzinfo=dt.timezone.utc)
    return resolved.astimezone(dt.timezone.utc)


def _coerce_uuid(value: uuid.UUID | str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def _clean_filters(filters: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in filters.items() if value not in (None, "")}


def _registered_meta_table_filter_candidates() -> list[dict[str, Any]]:
    base_filters: dict[str, Any] = {
        "identifier": getattr(
            BinanceAssetCharacteristicsTable,
            "__metatable_identifier__",
            BinanceAssetCharacteristicsTable.__name__,
        ),
        "namespace": getattr(BinanceAssetCharacteristicsTable, "__metatable_namespace__", None),
        "management_mode": "platform_managed",
    }
    table_name = BinanceAssetCharacteristicsTable.__table__.name
    return [
        _clean_filters({**base_filters, "physical_table_name": table_name}),
        _clean_filters({**base_filters, "storage_hash": table_name}),
    ]


def _resolve_registered_meta_table(
    *,
    timeout: int | float | tuple[float, float] | None = None,
) -> MetaTable | None:
    matched_meta_table: MetaTable | None = None
    for filters in _registered_meta_table_filter_candidates():
        matches = MetaTable.filter(timeout=timeout, **filters)
        if not matches:
            continue
        if len(matches) > 1:
            raise LookupError(
                "Multiple registered BinanceAssetCharacteristics MetaTables matched "
                f"filters {filters!r}."
            )
        matched_meta_table = matches[0]
        break
    return matched_meta_table


def ensure_binance_asset_characteristics_context(
    *,
    spot_runtime: Any | None = None,
    futures_runtime: Any | None = None,
    markets_runtime: Any | None = None,
    timeout: int | float | tuple[float, float] | None = None,
) -> MarketsRepositoryContext:
    runtime = (
        markets_runtime
        or spot_runtime
        or futures_runtime
        or create_spot_markets_runtime(timeout=timeout)
    )
    target_mapping = {
        str(fullname): str(meta_table_uid)
        for fullname, meta_table_uid in getattr(
            runtime,
            "target_meta_table_uid_by_fullname",
            {},
        ).items()
    }
    if not target_mapping:
        raise RuntimeError(
            "Spot markets runtime did not expose registered MetaTable mappings for "
            "BinanceAssetCharacteristics bootstrap."
        )

    table_fullname = str(BinanceAssetCharacteristicsTable.__table__.fullname)
    if table_fullname not in target_mapping:
        meta_table = _resolve_registered_meta_table(timeout=timeout)
        if meta_table is None:
            try:
                meta_table = BinanceAssetCharacteristicsTable.register(
                    target_meta_table_uid_by_fullname=target_mapping,
                    introspect=False,
                    timeout=timeout,
                )
            except ConflictError:
                meta_table = _resolve_registered_meta_table(timeout=timeout)
                if meta_table is None:
                    raise
        target_mapping[table_fullname] = str(meta_table.uid)

    return MarketsRepositoryContext(
        target_meta_table_uid_by_fullname=target_mapping,
        timeout=timeout,
        namespace=getattr(runtime, "namespace", None),
    )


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
        BinanceAssetCharacteristics.model_validate(row)
        for row in operation_result_rows(result)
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

        existing_by_unique_identifier = by_asset_unique_identifier.get(
            row.asset_unique_identifier
        )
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

    if asset_uid is not None and _coerce_uuid(resolved_row.asset_uid) != _coerce_uuid(
        asset_uid
    ):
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
    observed_at = _normalize_timestamp(
        source_retrieved_at or getattr(plan, "generated_at", None)
    )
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
    raise ValueError(
        f"Unsupported Binance futures_type for sidecar write: {futures_type!r}."
    )


def _enum_or_raw_value(value: Any) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value))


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
    observed_at = _normalize_timestamp(
        source_retrieved_at or getattr(plan, "generated_at", None)
    )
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
    "BinanceSpotAssetCharacteristicsLookup",
    "BinanceAssetCharacteristicsTable",
    "ensure_binance_asset_characteristics_context",
    "load_binance_spot_asset_characteristics_lookup",
    "resolve_binance_spot_asset_characteristics_by_identity",
    "write_binance_futures_asset_characteristics",
    "write_binance_spot_asset_characteristics",
]
