"""One-to-one ``AccountTable`` detail MetaTables for Binance accounts (ADR 0007 T2).

These mirror the asset-side ``BinanceAssetCharacteristicsTable``: Binance-only account metadata kept
out of the generic ms-markets ``AccountTable``, keyed one-to-one by ``account_uid``.

ms-markets extension-table idiom:

- ``BinanceMarketsMetaTableMixin, ProjectBase``; authored identity via
  ``__markets_base_identifier__``. ms-markets derives the active namespaced
  ``__metatable_identifier__`` from the project mixin namespace.
- ``account_uid`` is the **primary key and the foreign key** to ``AccountTable.uid`` via a plain,
  auto-named ``sqlalchemy.ForeignKey(AccountTable.__table__.c.uid, ondelete="CASCADE")``
  (no ``MetaTableForeignKey`` — the ``metatables`` client does not export one).
- indexes via ``markets_table_args(...)`` + auto-named ``Index(None, ...)``.

Point-in-time balances/positions are NOT stored here; they are timestamped holdings written to
``AccountHoldingsStorage`` (ADR 0007 T5). These tables are one-row-per-account current metadata.

Credentials (ADR 0021): each row also carries the account's Binance API key and secret as
``EncryptedString`` columns sealed under the application's ``BINANCE_CONNECTORS_DATA_KEY`` Secret
(MetaTables ADR 0025). Only a process granted that Secret can read them; everyone else, including
Organization admins of MetaTables, sees envelopes. ``api_key_fingerprint`` stays the plaintext
identity of the key (equality on an encrypted column is impossible by design).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import ClassVar

from msm.base import markets_table_args
from msm.models import AccountTable
from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, declared_attr, mapped_column
from sqlalchemy.types import JSON, Uuid

from metatables import EncryptedString

from ..base import ProjectBase
from ..metatable_mixins import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin
from ..settings import BINANCE_CONNECTORS_DATA_KEY_SECRET_NAME, PROJECT_NAMESPACE_SLUG

# Columns that hold a Binance credential. They are encrypted in the application process under the
# keyring in the ``BINANCE_CONNECTORS_DATA_KEY`` Secret (ADR 0021); the API, the Admin, the Analyst,
# raw SQL and the database only ever see envelopes. Never log, return or index them.
CREDENTIAL_COLUMNS: tuple[str, ...] = ("api_key", "api_secret")


def _account_uid_column() -> Mapped[uuid.UUID]:
    """Primary-key + foreign-key column to ``AccountTable.uid`` (one-to-one detail link)."""

    return mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(AccountTable.__table__.c.uid, ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
        sort_order=-1,
        info={"label": "Account UID", "description": "Canonical AccountTable.uid for this detail row."},
    )


class _BinanceAccountDetailCommon:
    """Shared common columns for both Binance account detail tables.

    Plain mixin (no Markets base) so it does not trigger the MetaTable ``__init_subclass__`` identity
    requirement; the concrete tables below combine it with ``MarketsMetaTableMixin, ProjectBase``.
    """

    @declared_attr
    def account_uid(cls) -> Mapped[uuid.UUID]:
        # Declared per table: SQLAlchemy copies a mixin's plain column with its key as text, which
        # ``ProjectBase``'s metadata, without Markets tables, cannot resolve.
        return _account_uid_column()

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
    api_key: Mapped[str | None] = mapped_column(
        EncryptedString(secret=BINANCE_CONNECTORS_DATA_KEY_SECRET_NAME),
        nullable=True,
        info={
            "label": "API Key",
            "description": (
                "Binance API key, encrypted in the application under the "
                "BINANCE_CONNECTORS_DATA_KEY Secret (ADR 0021). Null until credentials are stored."
            ),
        },
    )
    api_secret: Mapped[str | None] = mapped_column(
        EncryptedString(secret=BINANCE_CONNECTORS_DATA_KEY_SECRET_NAME),
        nullable=True,
        info={
            "label": "API Secret",
            "description": (
                "Binance API secret, encrypted in the application under the "
                "BINANCE_CONNECTORS_DATA_KEY Secret (ADR 0021). Null until credentials are stored."
            ),
        },
    )
    credentials_updated_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={
            "label": "Credentials Updated At",
            "description": "When api_key and api_secret were last stored or replaced (UTC).",
        },
    )
    credentials_updated_by_user_uid: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={
            "label": "Credentials Updated By",
            "description": (
                "UID of the person who last stored the credentials: the requester when the "
                "request worked for one, else the caller. Recorded, not enforced."
            ),
        },
    )
    # The account's owner (ADR 0022): set by the first registration, never changed by a rotation.
    owner_gateway_uid: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={
            "label": "Owner Gateway",
            "description": (
                "First half of the account's owner: the Main Sequence user UID of a Main Sequence "
                "owner, or the workload User UID of the gateway application that vouches for an "
                "external person; null when unknown or after removal."
            ),
        },
    )
    owner_user_uid: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        info={
            "label": "Owner User",
            "description": (
                "Second half of the account's owner: the same Main Sequence user UID for a Main "
                "Sequence owner, or the gateway application's opaque id for an external person; "
                "null when unknown or after removal."
            ),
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
    _BinanceAccountDetailCommon, ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, ProjectBase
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
        Index(None, "owner_gateway_uid", "owner_user_uid"),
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
    _BinanceAccountDetailCommon, ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, ProjectBase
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
        Index(None, "owner_gateway_uid", "owner_user_uid"),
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
    "CREDENTIAL_COLUMNS",
    "BinanceFuturesAccountDetail",
    "BinanceSpotAccountDetails",
]
