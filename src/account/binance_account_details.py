"""One-to-one ``AccountTable`` detail MetaTables for Binance accounts (ADR 0007 T2).

These mirror the asset-side ``BinanceAssetCharacteristicsTable``: Binance-only account metadata kept
out of the generic ms-markets ``AccountTable``, keyed one-to-one by ``account_uid``.

ms-markets extension-table idiom:

- ``BinanceMarketsMetaTableMixin, MarketsBase``; authored identity via
  ``__markets_base_identifier__``. ms-markets derives the active namespaced
  ``__metatable_identifier__`` from the project mixin namespace.
- ``account_uid`` is the **primary key and the foreign key** to ``AccountTable.uid`` via a plain,
  auto-named ``sqlalchemy.ForeignKey(f"{AccountTable.__table__.fullname}.uid", ondelete="CASCADE")``
  (no ``MetaTableForeignKey`` — it is no longer exported from ``mainsequence.meta_tables``).
- indexes via ``markets_table_args(...)`` + auto-named ``Index(None, ...)``.

Point-in-time balances/positions are NOT stored here; they are timestamped holdings written to
``AccountHoldingsStorage`` (ADR 0007 T5). These tables are one-row-per-account current metadata.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import ClassVar

from msm.base import MarketsBase, markets_table_args
from msm.models import AccountTable
from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON, Uuid

from ..metatables import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin
from ..settings import PROJECT_NAMESPACE_SLUG


def _account_uid_column() -> Mapped[uuid.UUID]:
    """Primary-key + foreign-key column to ``AccountTable.uid`` (one-to-one detail link)."""

    return mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            f"{AccountTable.__table__.fullname}.uid",
            ondelete="CASCADE",
        ),
        primary_key=True,
        nullable=False,
        info={"label": "Account UID", "description": "Canonical AccountTable.uid for this detail row."},
    )


class _BinanceAccountDetailCommon:
    """Shared common columns for both Binance account detail tables.

    Plain mixin (no Markets base) so it does not trigger the MetaTable ``__init_subclass__`` identity
    requirement; the concrete tables below combine it with ``MarketsMetaTableMixin, MarketsBase``.
    """

    account_uid: Mapped[uuid.UUID] = _account_uid_column()
    account_unique_identifier: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={"label": "Account Unique Identifier", "description": "Account.unique_identifier."},
    )
    account_family: Mapped[str] = mapped_column(
        String(32), nullable=False, info={"label": "Account Family", "description": "spot / usdm_futures."}
    )
    venue: Mapped[str] = mapped_column(
        String(64), nullable=False, info={"label": "Venue", "description": "BINANCE / BINANCE_FUTURES."}
    )
    api_key_fingerprint: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={
            "label": "API Key Fingerprint",
            "description": "sha256(api_key)[:16]; never the raw key or secret.",
        },
    )
    account_type: Mapped[str | None] = mapped_column(
        String(32), nullable=True, info={"label": "Account Type", "description": "Binance account type."}
    )
    can_trade: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, info={"label": "Can Trade", "description": "Binance canTrade flag."}
    )
    can_deposit: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, info={"label": "Can Deposit", "description": "Binance canDeposit flag."}
    )
    can_withdraw: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, info={"label": "Can Withdraw", "description": "Binance canWithdraw flag."}
    )
    update_time: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={"label": "Update Time", "description": "Binance updateTime as UTC."},
    )
    raw_account_payload: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
        info={
            "label": "Raw Account Payload",
            "description": "Full Binance account response sans balances/positions.",
        },
    )


class BinanceSpotAccountDetails(
    _BinanceAccountDetailCommon, ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, MarketsBase
):
    """Binance spot account detail row (``GET /api/v3/account``), keyed by AccountTable.uid."""

    __project_storage_concept__ = "acct_spot"
    __markets_base_identifier__ = "BinanceSpotAccountDetails"
    __metatable_description__ = (
        "Current Binance spot account capabilities, commissions, and sanitized exchange metadata "
        "linked one-to-one to a canonical ms-markets account."
    )
    __metatable_extra_hash_components__: ClassVar[dict[str, str]] = {
        "storage_name": f"{PROJECT_NAMESPACE_SLUG}_binance_spot_account_details",
    }
    __table_args__ = markets_table_args(
        "BinanceSpotAccountDetails",
        Index(None, "account_unique_identifier", unique=True),
        Index(None, "api_key_fingerprint"),
    )

    maker_commission: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, info={"label": "Maker Commission", "description": "makerCommission."}
    )
    taker_commission: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, info={"label": "Taker Commission", "description": "takerCommission."}
    )
    buyer_commission: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, info={"label": "Buyer Commission", "description": "buyerCommission."}
    )
    seller_commission: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, info={"label": "Seller Commission", "description": "sellerCommission."}
    )
    brokered: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, info={"label": "Brokered", "description": "brokered flag."}
    )
    require_self_trade_prevention: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={"label": "Require STP", "description": "requireSelfTradePrevention flag."},
    )
    permissions: Mapped[list | None] = mapped_column(
        JSON, nullable=True, info={"label": "Permissions", "description": "Account permissions list."}
    )


class BinanceFuturesAccountDetail(
    _BinanceAccountDetailCommon, ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, MarketsBase
):
    """Binance USD-M futures account detail row (``GET /fapi/v2/account``), keyed by AccountTable.uid."""

    __project_storage_concept__ = "acct_usdm"
    __markets_base_identifier__ = "BinanceFuturesAccountDetail"
    __metatable_description__ = (
        "Current Binance USD-M futures account capabilities and sanitized exchange metadata linked "
        "one-to-one to a canonical ms-markets account."
    )
    __metatable_extra_hash_components__: ClassVar[dict[str, str]] = {
        "storage_name": f"{PROJECT_NAMESPACE_SLUG}_binance_futures_account_detail",
    }
    __table_args__ = markets_table_args(
        "BinanceFuturesAccountDetail",
        Index(None, "account_unique_identifier", unique=True),
        Index(None, "api_key_fingerprint"),
    )

    fee_tier: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, info={"label": "Fee Tier", "description": "feeTier."}
    )
    multi_assets_margin: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, info={"label": "Multi-Assets Margin", "description": "multiAssetsMargin."}
    )
    trade_group_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, info={"label": "Trade Group ID", "description": "tradeGroupId."}
    )


__all__ = [
    "BinanceFuturesAccountDetail",
    "BinanceSpotAccountDetails",
]
