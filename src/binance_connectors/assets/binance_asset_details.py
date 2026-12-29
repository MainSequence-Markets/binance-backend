"""Project-owned Binance identity details for canonical ms-markets assets.

``AssetTable`` remains provider-neutral.  Every asset registered by this connector is keyed by
the immutable Binance asset UUID and has exactly one row in this table.  OpenFIGI details are a
separate, optional enrichment.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, ClassVar

from msm.api.base import MarketsMetaTableRow, operation_result_rows
from msm.base import markets_table_args
from msm.models import AssetTable
from pydantic import AliasChoices, ConfigDict, Field
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from binance_connectors.base import ProjectBase
from binance_connectors.metatables import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin

BINANCE_IDENTIFIER_PREFIX = "BINANCE::"

from binance_connectors.settings import INSTRUMENT_CLASS

from .reference import REFERENCE_TYPES

VISIBLE_ASSET_CLASSES = (INSTRUMENT_CLASS, *REFERENCE_TYPES)

ASSET_TYPE_BY_BINANCE_CLASS = {"crypto": "currency", "crypto_perp": "future", **REFERENCE_TYPES}
TRADING_CALENDAR_BY_BINANCE_CLASS = dict.fromkeys(ASSET_TYPE_BY_BINANCE_CLASS, "CRYPTO_24_7")


def normalize_binance_asset_id(value: uuid.UUID | str) -> uuid.UUID:
    """Return a validated Binance UUID."""
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value).strip())


def build_binance_unique_identifier(value: uuid.UUID | str) -> str:
    """Build the canonical provider-native ``Asset.unique_identifier``."""
    return f"{BINANCE_IDENTIFIER_PREFIX}{normalize_binance_asset_id(value)}"


def parse_binance_unique_identifier(value: str) -> uuid.UUID:
    """Parse a canonical Binance identifier, rejecting every other namespace."""
    if not value.startswith(BINANCE_IDENTIFIER_PREFIX):
        raise ValueError(f"Not a Binance asset identifier: {value!r}.")
    return normalize_binance_asset_id(value.removeprefix(BINANCE_IDENTIFIER_PREFIX))


def asset_type_from_binance_class(asset_class: str) -> str:
    """Map the Binance provider class to the small ms-markets asset taxonomy."""
    normalized = str(asset_class).strip().lower()
    try:
        return ASSET_TYPE_BY_BINANCE_CLASS[normalized]
    except KeyError as exc:
        supported = ", ".join(sorted(ASSET_TYPE_BY_BINANCE_CLASS))
        raise ValueError(
            f"Unsupported Binance asset_class {asset_class!r}. Supported values: {supported}."
        ) from exc


def trading_calendar_from_binance_class(asset_class: str) -> str:
    """The ``unique_identifier`` of the stored calendar a Binance class trades on."""
    normalized = str(asset_class).strip().lower()
    try:
        return TRADING_CALENDAR_BY_BINANCE_CLASS[normalized]
    except KeyError as exc:
        supported = ", ".join(sorted(TRADING_CALENDAR_BY_BINANCE_CLASS))
        raise ValueError(
            f"Unsupported Binance asset_class {asset_class!r}. Supported values: {supported}."
        ) from exc


class BinanceAssetDetailsTable(
    ProjectStorageNameMixin,
    BinanceMarketsMetaTableMixin,
    ProjectBase,
):
    """Required Binance provider details, one row per connector-owned Asset."""

    __project_storage_concept__ = "asset_binance"
    __markets_base_identifier__ = "BinanceAssetDetails"
    __metatable_description__ = (
        "One row per asset registered from Binance. Reference data includes "
        "the connector instrument ID, ticker symbol, listing exchange, "
        "catalog status and trading permissions, taken from the Binance trading asset catalog each "
        "time the asset is registered."
    )
    __metatable_labels__ = ["crypto", "reference-data", "binance"]
    __table_args__ = markets_table_args(
        "BinanceAssetDetails",
        Index(None, "binance_asset_id", unique=True),
        Index(None, "symbol"),
        Index(None, "asset_class", "symbol"),
        Index(None, "exchange"),
    )

    asset_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(AssetTable.__table__.c.uid, ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
        info={
            "label": "Asset UID",
            "description": "Main Sequence asset UID of the registered asset these details describe.",
        },
    )
    binance_asset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        info={
            "label": "Binance asset ID",
            "description": (
                "Immutable UUID Binance assigns to the asset; the asset's Main Sequence unique "
                "identifier is BINANCE:: followed by this UUID."
            ),
        },
    )
    symbol: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        info={
            "label": "Symbol",
            "description": (
                "Upper-case ticker symbol Binance listed the asset under at the latest "
                "registration, for example IVV; unlike the Binance asset ID it can change."
            ),
        },
    )
    name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        info={
            "label": "Name",
            "description": "Company or fund name Binance reports; null when Binance reports none.",
        },
    )
    asset_class: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={
            "label": "Asset class",
            "description": "Binance asset class: crypto, us_option, crypto or crypto_perp.",
        },
    )
    exchange: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        info={
            "label": "Exchange",
            "description": (
                "Binance listing exchange code, such as NASDAQ, CRYPTO_24_7, ARCA, AMEX, BATS or OTC; "
                "null or empty when Binance reports none."
            ),
        },
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={
            "label": "Catalog status",
            "description": (
                "Status of the asset in the Binance catalog at the latest registration: active or "
                "inactive."
            ),
        },
    )
    tradable: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        info={
            "label": "Tradable",
            "description": "Whether Binance accepted orders for the asset at the latest registration.",
        },
    )
    marginable: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Marginable",
            "description": (
                "Whether Binance lets the asset be bought on margin; null when Binance did not "
                "report it."
            ),
        },
    )
    shortable: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Shortable",
            "description": (
                "Whether Binance allows short selling the asset; null when Binance did not report it."
            ),
        },
    )
    easy_to_borrow: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Easy to borrow",
            "description": (
                "Whether Binance classifies the asset as easy to borrow for short selling; null "
                "when Binance did not report it."
            ),
        },
    )
    fractionable: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Fractionable",
            "description": (
                "Whether Binance accepts fractional-share orders for the asset; null when Binance "
                "did not report it."
            ),
        },
    )
    attributes: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        info={
            "label": "Attributes",
            "description": (
                "JSON list of Binance asset attribute codes, such as ptp_no_exception, ipo or "
                "has_options; an empty list when Binance reports none."
            ),
        },
    )
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
        info={
            "label": "Raw payload",
            "description": (
                "Binance asset record exactly as the trading API returned it, as a JSON object; "
                "null when it was not captured."
            ),
        },
    )
    refreshed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        info={
            "label": "Refreshed at",
            "description": "Time, in UTC, these details were last read from the Binance catalog.",
        },
    )


class BinanceAssetDetails(MarketsMetaTableRow):
    """Typed row API for ``BinanceAssetDetailsTable``."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    __table__: ClassVar[type[BinanceAssetDetailsTable]] = BinanceAssetDetailsTable
    # Own tables only: the Asset foreign key is a reference by physical name (ms-markets ADR 0047).
    __required_tables__: ClassVar[list[type[Any]]] = [BinanceAssetDetailsTable]
    __upsert_keys__: ClassVar[tuple[str, ...]] = ("asset_uid",)

    uid: uuid.UUID = Field(validation_alias=AliasChoices("uid", "asset_uid"))
    asset_uid: uuid.UUID
    binance_asset_id: uuid.UUID
    symbol: str
    name: str | None
    asset_class: str
    exchange: str | None
    status: str
    tradable: bool
    marginable: bool | None
    shortable: bool | None
    easy_to_borrow: bool | None
    fractionable: bool | None
    attributes: list[str]
    raw_payload: dict[str, Any] | None
    refreshed_at: dt.datetime


def binance_details_for_asset_uid(asset_uid: uuid.UUID | str) -> BinanceAssetDetails | None:
    """Return the required Binance detail row for one Asset UID."""
    rows = BinanceAssetDetails.filter(
        asset_uid=str(asset_uid), asset_class__in=list(VISIBLE_ASSET_CLASSES), limit=1
    )
    return rows[0] if rows else None


def binance_details_for_asset_id(binance_asset_id: uuid.UUID | str) -> BinanceAssetDetails | None:
    """Return the Binance detail row for one immutable provider UUID."""
    rows = BinanceAssetDetails.filter(
        binance_asset_id=str(normalize_binance_asset_id(binance_asset_id)),
        asset_class__in=list(VISIBLE_ASSET_CLASSES),
        limit=1,
    )
    return rows[0] if rows else None


def upsert_binance_asset_details(
    *,
    asset_uid: uuid.UUID | str,
    values: dict[str, Any],
) -> BinanceAssetDetails:
    """Create or refresh the required Binance sidecar for an Asset."""
    from msm.api.assets import Asset
    from msm.bootstrap import resolve_runtime
    from msm.repositories.crud import upsert_model

    binance_asset_id = normalize_binance_asset_id(values["binance_asset_id"])
    asset = Asset.get_by_uid(asset_uid)
    if asset is None:
        raise LookupError(f"Main Sequence Asset {asset_uid!s} does not exist.")
    expected_identifier = build_binance_unique_identifier(binance_asset_id)
    if asset.unique_identifier != expected_identifier:
        raise ValueError(
            "Binance asset detail identity does not match its parent Asset: "
            f"expected {expected_identifier!r}, got {asset.unique_identifier!r}."
        )

    runtime = resolve_runtime(
        models=[BinanceAssetDetailsTable],
        row_model_name="BinanceAssetDetails",
    )
    result = upsert_model(
        runtime.context,
        model=BinanceAssetDetailsTable,
        values={"asset_uid": asset_uid, **values, "binance_asset_id": binance_asset_id},
        conflict_columns=("asset_uid",),
    )
    rows = operation_result_rows(result)
    if not rows:
        raise RuntimeError("Binance asset detail upsert returned no row.")
    return BinanceAssetDetails.model_validate(rows[0])


def project_asset_models() -> list[type]:
    """Project-owned asset MetaTables for migrations and runtime attachment."""
    return [BinanceAssetDetailsTable]


__all__ = [
    "BINANCE_IDENTIFIER_PREFIX",
    "BinanceAssetDetails",
    "BinanceAssetDetailsTable",
    "binance_details_for_asset_id",
    "binance_details_for_asset_uid",
    "asset_type_from_binance_class",
    "build_binance_unique_identifier",
    "normalize_binance_asset_id",
    "parse_binance_unique_identifier",
    "project_asset_models",
    "upsert_binance_asset_details",
]
