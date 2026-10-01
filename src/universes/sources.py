"""Durable market-cap selection sources for connector-owned universes."""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import uuid
from collections.abc import Sequence
from typing import Any, ClassVar

from msm.api.base import MarketsMetaTableRow, operation_result_rows
from msm.base import MarketsBase, markets_table_args, new_markets_uid
from pydantic import ConfigDict
from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON, Uuid

from mainsequence.client.exceptions import ConflictError
from src.metatables import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin

UTC = dt.timezone.utc
SOURCE_KIND_MARKET_CAP = "market_cap"
SOURCE_KIND_STABLECOINS = "stablecoins"
PROVIDER_COINLORE = "coinlore"
PROVIDER_MANUAL = "manual"
DENOMINATION_USD = "USD"
MAX_TOP_N = 2000
MAX_EXCLUDED_CURRENCY_SYMBOLS = 2000
_CURRENCY_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9+.-]{0,19}$")
SEMANTIC_FIELDS = (
    "source_kind",
    "provider",
    "top_n",
    "denomination",
    "exclude_stablecoins",
    "excluded_currency_symbols",
)


def utc_now() -> dt.datetime:
    return dt.datetime.now(UTC).replace(microsecond=0)


class UniverseSourceTable(ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, MarketsBase):
    """One durable, provider-backed base-currency selection recipe."""

    __project_storage_concept__ = "universe_source"
    __markets_base_identifier__ = "UniverseSource"
    __metatable_description__ = (
        "Connector-owned market-cap universe source configurations. Provider transport settings "
        "are deliberately excluded from the durable business identity."
    )
    __table_args__ = markets_table_args(
        "UniverseSource",
        CheckConstraint("top_n BETWEEN 1 AND 2000", name="valid_top_n"),
        Index(None, "source_kind"),
        Index(None, "provider"),
        Index(None, "enabled"),
        Index(
            None,
            "source_kind",
            "provider",
            "top_n",
            "denomination",
            "exclude_stablecoins",
            "excluded_currency_symbols_hash",
            unique=True,
        ),
    )

    uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_markets_uid,
        info={"label": "Source UID", "description": "Stable UUID identity of this source."},
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={"label": "Name", "description": "Human-readable source name."},
    )
    source_kind: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={
            "label": "Source Kind",
            "description": "Selection algorithm: market_cap or the internal stablecoins registry.",
        },
    )
    provider: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={
            "label": "Provider",
            "description": "Observation provider: coinlore or manual membership.",
        },
    )
    top_n: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        info={
            "label": "Top N",
            "description": (
                "Number of ranked base currencies to select; internal stablecoin sources use "
                "the fixed sentinel value 1 because their cardinality is category-derived."
            ),
        },
    )
    denomination: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        info={"label": "Denomination", "description": "Market-cap denomination; currently USD."},
    )
    exclude_stablecoins: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        info={
            "label": "Exclude Stablecoins",
            "description": "Whether maintained stablecoin symbols are excluded from selection.",
        },
    )
    excluded_currency_symbols: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        info={
            "label": "Excluded Currency Symbols",
            "description": (
                "Canonical uppercase currency symbols explicitly removed before Top-N selection."
            ),
        },
    )
    excluded_currency_symbols_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        info={
            "label": "Excluded Currency Symbols Hash",
            "description": (
                "Deterministic hash of the normalized exclusion set used for semantic uniqueness."
            ),
        },
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        info={"label": "Enabled", "description": "Whether this source may be previewed and run."},
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        info={"label": "Created At", "description": "UTC time when the source was created."},
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        info={"label": "Updated At", "description": "UTC time of the latest source change."},
    )


class UniverseSource(MarketsMetaTableRow):
    model_config = ConfigDict(extra="ignore", frozen=True)

    __table__: ClassVar[type[UniverseSourceTable]] = UniverseSourceTable
    __required_tables__: ClassVar[list[type[UniverseSourceTable]]] = [UniverseSourceTable]

    name: str
    source_kind: str
    provider: str
    top_n: int
    denomination: str
    exclude_stablecoins: bool
    excluded_currency_symbols: tuple[str, ...] = ()
    enabled: bool
    created_at: dt.datetime
    updated_at: dt.datetime


def normalize_currency_symbols(
    symbols: Sequence[str] | None,
    *,
    field_name: str = "currency_symbols",
) -> tuple[str, ...]:
    if symbols is None:
        return ()
    if isinstance(symbols, (str, bytes)):
        raise ValueError(f"{field_name} must be a list of currency symbols.")
    if len(symbols) > MAX_EXCLUDED_CURRENCY_SYMBOLS:
        raise ValueError(
            f"{field_name} may contain at most {MAX_EXCLUDED_CURRENCY_SYMBOLS} symbols."
        )
    normalized: set[str] = set()
    for value in symbols:
        if not isinstance(value, str):
            raise ValueError(f"Every {field_name} entry must be a string.")
        symbol = value.strip().upper()
        if not _CURRENCY_SYMBOL_PATTERN.fullmatch(symbol):
            raise ValueError(f"Invalid currency symbol {value!r} in {field_name}.")
        normalized.add(symbol)
    return tuple(sorted(normalized))


def normalize_excluded_currency_symbols(
    symbols: Sequence[str] | None,
) -> tuple[str, ...]:
    return normalize_currency_symbols(
        symbols,
        field_name="excluded_currency_symbols",
    )


def excluded_currency_symbols_hash(symbols: Sequence[str]) -> str:
    normalized = normalize_excluded_currency_symbols(symbols)
    return hashlib.sha256("\x00".join(normalized).encode("utf-8")).hexdigest()


def normalize_source_values(
    *,
    name: str,
    source_kind: str = SOURCE_KIND_MARKET_CAP,
    provider: str = PROVIDER_COINLORE,
    top_n: int,
    denomination: str = DENOMINATION_USD,
    exclude_stablecoins: bool = True,
    excluded_currency_symbols: Sequence[str] | None = None,
) -> dict[str, Any]:
    normalized_name = (name or "").strip()
    normalized_kind = (source_kind or "").strip().lower()
    normalized_provider = (provider or "").strip().lower()
    normalized_denomination = (denomination or "").strip().upper()
    if not normalized_name:
        raise ValueError("Universe source name must not be empty.")
    if isinstance(top_n, bool) or not 1 <= int(top_n) <= MAX_TOP_N:
        raise ValueError(f"Universe top_n must be between 1 and {MAX_TOP_N}.")
    if normalized_denomination != DENOMINATION_USD:
        raise ValueError("Universe denomination must be USD.")
    normalized_exclusions = normalize_excluded_currency_symbols(excluded_currency_symbols)
    if normalized_kind == SOURCE_KIND_MARKET_CAP:
        if normalized_provider != PROVIDER_COINLORE:
            raise ValueError("Market-cap Universe provider must be coinlore.")
    elif normalized_kind == SOURCE_KIND_STABLECOINS:
        if normalized_provider != PROVIDER_MANUAL:
            raise ValueError("Stablecoin Universe provider must be manual.")
        if int(top_n) != 1:
            raise ValueError("Stablecoin Universe sources use top_n=1 as an internal sentinel.")
        if exclude_stablecoins:
            raise ValueError("Stablecoin Universe sources cannot exclude stablecoins.")
        if normalized_exclusions:
            raise ValueError("Stablecoin Universe sources do not accept currency exclusions.")
    else:
        raise ValueError("Universe source_kind must be market_cap or stablecoins.")
    return {
        "name": normalized_name,
        "source_kind": normalized_kind,
        "provider": normalized_provider,
        "top_n": int(top_n),
        "denomination": normalized_denomination,
        "exclude_stablecoins": bool(exclude_stablecoins),
        "excluded_currency_symbols": list(normalized_exclusions),
        "excluded_currency_symbols_hash": excluded_currency_symbols_hash(normalized_exclusions),
    }


def _start_runtime() -> Any:
    from src.assets.msm_runtime import create_universe_markets_runtime

    return create_universe_markets_runtime()


def _find_source_by_semantic_values(
    *, context: Any, values: dict[str, Any]
) -> UniverseSource | None:
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    statement = select(UniverseSourceTable).where(
        UniverseSourceTable.source_kind == values["source_kind"],
        UniverseSourceTable.provider == values["provider"],
        UniverseSourceTable.top_n == values["top_n"],
        UniverseSourceTable.denomination == values["denomination"],
        UniverseSourceTable.exclude_stablecoins == values["exclude_stablecoins"],
        UniverseSourceTable.excluded_currency_symbols_hash
        == values["excluded_currency_symbols_hash"],
    )
    operation = compile_markets_statement(
        statement.limit(1),
        context=context,
        operation="select",
        models=[UniverseSourceTable],
        access="read",
    )
    rows = operation_result_rows(execute_markets_operation(operation, context=context))
    return UniverseSource.model_validate(rows[0]) if rows else None


def create_universe_source(
    *,
    name: str,
    top_n: int,
    source_kind: str = SOURCE_KIND_MARKET_CAP,
    provider: str = PROVIDER_COINLORE,
    denomination: str = DENOMINATION_USD,
    exclude_stablecoins: bool = True,
    excluded_currency_symbols: Sequence[str] | None = None,
    enabled: bool = True,
    uid: uuid.UUID | str | None = None,
) -> UniverseSource:
    from msm.bootstrap import resolve_runtime
    from msm.repositories.crud import create_model

    values = {
        **normalize_source_values(
            name=name,
            source_kind=source_kind,
            provider=provider,
            top_n=top_n,
            denomination=denomination,
            exclude_stablecoins=exclude_stablecoins,
            excluded_currency_symbols=excluded_currency_symbols,
        ),
        "enabled": bool(enabled),
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    if uid is not None:
        values["uid"] = uuid.UUID(str(uid))
    _start_runtime()
    runtime = resolve_runtime(models=[UniverseSourceTable], row_model_name="UniverseSource")
    existing = _find_source_by_semantic_values(context=runtime.context, values=values)
    if existing is not None:
        return existing
    try:
        result = create_model(runtime.context, model=UniverseSourceTable, values=values)
    except ConflictError:
        existing = _find_source_by_semantic_values(context=runtime.context, values=values)
        if existing is not None:
            return existing
        raise
    rows = operation_result_rows(result)
    if not rows:
        raise RuntimeError("Universe source create returned no row.")
    return UniverseSource.model_validate(rows[0])


def get_universe_source(source_uid: uuid.UUID | str) -> UniverseSource | None:
    _start_runtime()
    return UniverseSource.get_by_uid(source_uid)


def get_stablecoin_universe_source() -> UniverseSource | None:
    """Return the one internal source marker for the user-maintained Stablecoins Universe."""

    _start_runtime()
    rows = UniverseSource.filter(
        source_kind=SOURCE_KIND_STABLECOINS,
        provider=PROVIDER_MANUAL,
        limit=2,
    )
    if len(rows) > 1:
        raise RuntimeError("Multiple stablecoin Universe sources are registered.")
    return rows[0] if rows else None


def list_universe_sources(
    *,
    limit: int = 25,
    offset: int = 0,
    search: str | None = None,
    enabled: bool | None = None,
    ordering: str = "name",
) -> tuple[list[UniverseSource], int]:
    from msm.bootstrap import resolve_runtime
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import func, or_, select

    _start_runtime()
    runtime = resolve_runtime(models=[UniverseSourceTable], row_model_name="UniverseSource")
    statement = select(UniverseSourceTable)
    if enabled is not None:
        statement = statement.where(UniverseSourceTable.enabled == enabled)
    if search:
        pattern = f"%{search.strip()}%"
        statement = statement.where(
            or_(
                UniverseSourceTable.name.ilike(pattern),
                UniverseSourceTable.source_kind.ilike(pattern),
                UniverseSourceTable.provider.ilike(pattern),
            )
        )
    count_statement = select(func.count().label("count")).select_from(
        statement.order_by(None).subquery()
    )
    descending = ordering.startswith("-")
    key = ordering.removeprefix("-")
    columns = {
        "name": UniverseSourceTable.name,
        "top_n": UniverseSourceTable.top_n,
        "updated_at": UniverseSourceTable.updated_at,
    }
    if key not in columns:
        raise ValueError(f"Unsupported universe-source ordering {ordering!r}.")
    order = columns[key].desc() if descending else columns[key].asc()
    models = [UniverseSourceTable]
    page_operation = compile_markets_statement(
        statement.order_by(order, UniverseSourceTable.uid.asc()).limit(limit).offset(offset),
        context=runtime.context,
        operation="select",
        models=models,
        access="read",
    )
    count_operation = compile_markets_statement(
        count_statement,
        context=runtime.context,
        operation="select",
        models=models,
        access="read",
    )
    items = [
        UniverseSource.model_validate(row)
        for row in operation_result_rows(
            execute_markets_operation(page_operation, context=runtime.context)
        )
    ]
    count_rows = operation_result_rows(
        execute_markets_operation(count_operation, context=runtime.context)
    )
    return items, int(count_rows[0].get("count", 0)) if count_rows else 0


def update_universe_source(source_uid: uuid.UUID | str, **changes: Any) -> UniverseSource:
    current = get_universe_source(source_uid)
    if current is None:
        raise LookupError(f"Universe source {source_uid!s} does not exist.")
    allowed = {*SEMANTIC_FIELDS, "name", "enabled"}
    unknown = set(changes) - allowed
    if unknown:
        raise ValueError(f"Unsupported universe-source fields: {', '.join(sorted(unknown))}.")
    supplied = {key: value for key, value in changes.items() if value is not None}
    if not supplied:
        raise ValueError("At least one universe-source field must be provided.")
    if set(supplied).intersection(SEMANTIC_FIELDS):
        from src.universes.registry import get_asset_universe_by_source_uid

        linked = get_asset_universe_by_source_uid(source_uid)
        if linked is not None:
            raise ValueError(
                f"Universe source {source_uid!s} is linked to Asset Universe {linked.uid!s}; "
                "semantic fields are immutable after linking."
            )
    normalized = normalize_source_values(
        name=str(supplied.get("name", current.name)),
        source_kind=str(supplied.get("source_kind", current.source_kind)),
        provider=str(supplied.get("provider", current.provider)),
        top_n=int(supplied.get("top_n", current.top_n)),
        denomination=str(supplied.get("denomination", current.denomination)),
        exclude_stablecoins=bool(supplied.get("exclude_stablecoins", current.exclude_stablecoins)),
        excluded_currency_symbols=supplied.get(
            "excluded_currency_symbols", current.excluded_currency_symbols
        ),
    )
    values: dict[str, Any] = {**normalized, "updated_at": utc_now()}
    if "enabled" in supplied:
        values["enabled"] = bool(supplied["enabled"])
    return UniverseSource.update(source_uid, values)


def delete_universe_source(source_uid: uuid.UUID | str) -> dict[str, Any]:
    if get_universe_source(source_uid) is None:
        raise LookupError(f"Universe source {source_uid!s} does not exist.")
    from src.universes.registry import get_asset_universe_by_source_uid

    linked = get_asset_universe_by_source_uid(source_uid)
    if linked is not None:
        raise ValueError(
            f"Universe source {source_uid!s} is linked to Asset Universe {linked.uid!s} "
            "and cannot be deleted."
        )
    return UniverseSource.delete(source_uid)


__all__ = [
    "DENOMINATION_USD",
    "MAX_EXCLUDED_CURRENCY_SYMBOLS",
    "MAX_TOP_N",
    "PROVIDER_COINLORE",
    "PROVIDER_MANUAL",
    "SEMANTIC_FIELDS",
    "SOURCE_KIND_MARKET_CAP",
    "SOURCE_KIND_STABLECOINS",
    "UniverseSource",
    "UniverseSourceTable",
    "create_universe_source",
    "delete_universe_source",
    "excluded_currency_symbols_hash",
    "get_stablecoin_universe_source",
    "get_universe_source",
    "list_universe_sources",
    "normalize_currency_symbols",
    "normalize_source_values",
    "normalize_excluded_currency_symbols",
    "update_universe_source",
]
