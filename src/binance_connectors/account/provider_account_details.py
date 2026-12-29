"""Account registration metadata and current balances for the two Binance families.

Both tables use the same managed credentials and encrypted columns. Only financial fields
reported by the venue have a value. Historical holdings belong to Markets.
"""

from __future__ import annotations

import datetime as dt
import uuid

from msm.base import markets_table_args
from msm.models import AccountTable
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from binance_connectors.base import ProjectBase
from binance_connectors.metatables import BinanceMarketsMetaTableMixin, ProjectStorageNameMixin
from binance_connectors.settings import CREDENTIAL_SECRET_NAME
from metatables import EncryptedString

# Money precision. Binance returns money as strings to preserve precision; store as Numeric.
_MONEY = Numeric(38, 12)

# Current numeric account financials captured on the detail row. Includes the six live-API-only
# fields (effective_buying_power, bod_dtbp, position_market_value, pending_reg_taf_fees,
# intraday_adjustments) populated from the raw account payload when present.
ACCOUNT_BALANCE_NUMERIC_COLUMNS: tuple[str, ...] = (
    "cash",
    "equity",
    "last_equity",
    "long_market_value",
    "short_market_value",
    "position_market_value",
    "buying_power",
    "regt_buying_power",
    "daytrading_buying_power",
    "non_marginable_buying_power",
    "options_buying_power",
    "effective_buying_power",
    "bod_dtbp",
    "initial_margin",
    "maintenance_margin",
    "last_maintenance_margin",
    "sma",
    "accrued_fees",
    "pending_reg_taf_fees",
    "pending_transfer_in",
    "pending_transfer_out",
    "intraday_adjustments",
)

# Column label and meaning of each balance column; ``info`` adds the unit and what null means.
_ACCOUNT_BALANCE_INFO: dict[str, tuple[str, str]] = {
    "cash": ("Cash", "Cash balance, negative while the account borrows on margin"),
    "equity": ("Equity", "Account equity: cash plus the market value of all positions"),
    "last_equity": ("Previous close equity", "Account equity at the previous trading day's close"),
    "long_market_value": ("Long market value", "Market value of all long positions"),
    "short_market_value": (
        "Short market value",
        "Market value of all short positions, zero or negative",
    ),
    "position_market_value": ("Position market value", "Market value of all open positions"),
    "buying_power": ("Buying power", "Buying power available for new orders"),
    "regt_buying_power": (
        "Reg T buying power",
        "Overnight buying power under Regulation T margin rules",
    ),
    "daytrading_buying_power": (
        "Day-trading buying power",
        "Buying power available for day trades under pattern-day-trader rules",
    ),
    "non_marginable_buying_power": (
        "Non-marginable buying power",
        "Buying power for securities that cannot be bought on margin",
    ),
    "options_buying_power": ("Options buying power", "Buying power available for options trades"),
    "effective_buying_power": (
        "Effective buying power",
        "Buying power Binance applies to the next order",
    ),
    "bod_dtbp": (
        "Opening day-trading power",
        "Day-trading buying power at the start of the trading day",
    ),
    "initial_margin": ("Initial margin", "Initial margin requirement of the open positions"),
    "maintenance_margin": (
        "Maintenance margin",
        "Maintenance margin requirement of the open positions",
    ),
    "last_maintenance_margin": (
        "Previous maintenance margin",
        "Maintenance margin requirement at the previous trading day's close",
    ),
    "sma": (
        "Special memorandum account",
        "Special memorandum account (SMA) balance under Regulation T",
    ),
    "accrued_fees": ("Accrued fees", "Fees accrued and not yet charged to the account"),
    "pending_reg_taf_fees": (
        "Pending regulatory fees",
        "SEC and FINRA trading activity (Reg/TAF) fees not yet charged",
    ),
    "pending_transfer_in": ("Pending transfers in", "Deposits started but not yet settled"),
    "pending_transfer_out": ("Pending transfers out", "Withdrawals started but not yet settled"),
    "intraday_adjustments": (
        "Intraday adjustments",
        "Cash adjustments applied during the current trading day",
    ),
}


def _account_uid_pk_fk() -> Mapped[uuid.UUID]:
    """One-to-one detail link: primary key + foreign key to ``AccountTable.uid``."""
    return mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(AccountTable.__table__.c.uid, ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
        info={
            "label": "Account UID",
            "description": (
                "Main Sequence account UID of the registered Binance account these details describe."
            ),
        },
    )


from binance_connectors.settings import FAMILY


class _AccountColumns:
    """Common account state. The keyring binds credentials to the family-specific table."""

    from sqlalchemy.orm import declared_attr

    @declared_attr
    def account_uid(cls) -> Mapped[uuid.UUID]:
        return _account_uid_pk_fk()

    account_unique_identifier: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        info={
            "label": "Account identifier",
            "description": (
                "Main Sequence account unique identifier: the Binance account number followed by "
                "__BINANCE for a live account or __BINANCE_PAPER for a paper account."
            ),
        },
    )
    # Copies of the Markets Account's name and active flag, so the registration listing pages,
    # filters and orders on this table alone (ms-markets ADR 0047, decision 4). Every write path
    # here sets them with the Account; `binance-connectors account backfill-listing-fields` fills
    # rows registered before revision 0019. Reads still return the Account's own values.
    account_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        info={
            "label": "Account name",
            "description": (
                "Display name of the Main Sequence account, copied from the account when this "
                "application registers, renames or refreshes it; null until it is copied."
            ),
        },
    )
    account_is_active: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Account active",
            "description": (
                "Whether the Main Sequence account is active, copied from the account when this "
                "application registers, updates or refreshes it; null until it is copied."
            ),
        },
    )
    binance_account_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        info={"label": "Binance account ID", "description": "UUID Binance assigns to the account."},
    )
    account_number: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        info={
            "label": "Account number",
            "description": "Binance brokerage account number shown to the account holder.",
        },
    )
    api_key_fingerprint: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        info={
            "label": "API key fingerprint",
            "description": (
                "First 16 hexadecimal characters of the SHA-256 hash of the Binance API key ID, "
                "which recognizes a key without storing it; the secret key is never hashed."
            ),
        },
    )
    # Removing keys clears both columns and keeps the owner (ADR 0021).
    api_key: Mapped[str | None] = mapped_column(
        EncryptedString(secret=CREDENTIAL_SECRET_NAME),
        nullable=True,
        info={
            "label": "API key",
            "description": (
                "Binance API key ID, encrypted by the application under the "
                f"{CREDENTIAL_SECRET_NAME} Secret; readable only by a process granted that "
                "Secret. Null after key removal."
            ),
        },
    )
    api_secret: Mapped[str | None] = mapped_column(
        EncryptedString(secret=CREDENTIAL_SECRET_NAME),
        nullable=True,
        info={
            "label": "Secret key",
            "description": (
                "Binance secret key, encrypted by the application under the "
                f"{CREDENTIAL_SECRET_NAME} Secret; readable only by a process granted that "
                "Secret. Null after key removal."
            ),
        },
    )
    # Revision 0030 dropped the four Secret reference columns of ADR 0011 (issue #13).
    credential_source: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        info={
            "label": "Credential source",
            "description": ("Managed credentials entered through the API or the site."),
        },
    )
    credentials_updated_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={
            "label": "Credentials updated at",
            "description": (
                "Time, in UTC, the stored keys last changed; null when no change was recorded."
            ),
        },
    )
    credentials_updated_by_user_uid: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={
            "label": "Credentials updated by",
            "description": (
                "Main Sequence user UID of the person who last changed the credentials; null "
                "when unknown."
            ),
        },
    )
    # The account's owner (ADR 0019): set at the first registration, never changed by a rotation.
    owner_gateway_uid: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        info={
            "label": "Owner gateway",
            "description": (
                "First half of the account's owner: the Main Sequence user UID of a Main "
                "Sequence owner, or the workload User UID of the gateway application that "
                "vouches for an external person; null when unknown."
            ),
        },
    )
    owner_user_uid: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        info={
            "label": "Owner user",
            "description": (
                "Second half of the account's owner: the same Main Sequence user UID for a Main "
                "Sequence owner, or the gateway application's opaque id for an external person; "
                "null when unknown."
            ),
        },
    )
    is_paper: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        info={
            "label": "Paper account",
            "description": "True for a Binance paper-trading account, false for a live account.",
        },
    )
    # capture time of the current-financials snapshot held on this row.
    snapshot_time: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={
            "label": "Snapshot time",
            "description": (
                "Time, in UTC, the status and balances on this row were read from Binance; null "
                "when no read was recorded."
            ),
        },
    )
    status: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        info={
            "label": "Account status",
            "description": (
                "Binance account status code, such as ACTIVE, ONBOARDING, ACCOUNT_UPDATED or "
                "ACCOUNT_CLOSED; null when Binance did not report it."
            ),
        },
    )
    crypto_status: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        info={
            "label": "Crypto status",
            "description": (
                "Binance crypto trading status code, using the account status codes; null when "
                "Binance did not report it."
            ),
        },
    )
    currency: Mapped[str | None] = mapped_column(
        String(8),
        nullable=True,
        info={
            "label": "Currency",
            "description": (
                "Quote currency for this installation; null when Binance did not report it."
            ),
        },
    )
    multiplier: Mapped[str | None] = mapped_column(
        String(8),
        nullable=True,
        info={
            "label": "Margin multiplier",
            "description": (
                "Buying power multiplier Binance applies: 1 for a cash account, 2 for Reg T "
                "margin, 4 for pattern-day-trader margin; null when Binance did not report it."
            ),
        },
    )
    pattern_day_trader: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Pattern day trader",
            "description": (
                "Whether Binance flags the account as a pattern day trader under FINRA rules; "
                "null when Binance did not report it."
            ),
        },
    )
    daytrade_count: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        info={
            "label": "Day trade count",
            "description": (
                "Number of day trades in the last five trading days; null when Binance did not "
                "report it."
            ),
        },
    )
    shorting_enabled: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Shorting enabled",
            "description": (
                "Whether the account may sell short; null when Binance did not report it."
            ),
        },
    )
    trading_blocked: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Trading blocked",
            "description": (
                "Whether Binance blocks the account from placing orders; null when Binance did not "
                "report it."
            ),
        },
    )
    transfers_blocked: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Transfers blocked",
            "description": (
                "Whether Binance blocks deposits and withdrawals; null when Binance did not report "
                "it."
            ),
        },
    )
    account_blocked: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Account blocked",
            "description": (
                "Whether Binance blocks all activity on the account; null when Binance did not "
                "report it."
            ),
        },
    )
    trade_suspended_by_user: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Trading suspended by holder",
            "description": (
                "Whether the account holder suspended trading; null when Binance did not report it."
            ),
        },
    )
    options_approved_level: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        info={
            "label": "Options approved level",
            "description": (
                "Options trading level Binance approved, from 0 (no options) to 3; null when "
                "Binance did not report it."
            ),
        },
    )
    options_trading_level: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        info={
            "label": "Options trading level",
            "description": (
                "Options trading level in effect, from 0 (no options) to 3; null when Binance did "
                "not report it."
            ),
        },
    )
    balance_asof: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        info={
            "label": "Balance as of",
            "description": (
                "Date, as YYYY-MM-DD, that the previous-day figures such as previous close "
                "equity refer to; null when Binance did not report it."
            ),
        },
    )
    created_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        info={
            "label": "Account opened at",
            "description": (
                "Time, in UTC, Binance created the brokerage account; null when Binance did not "
                "report it."
            ),
        },
    )
    # Account configuration (GET /v2/account/configurations).
    dtbp_check: Mapped[str | None] = mapped_column(
        String(8),
        nullable=True,
        info={
            "label": "Buying power check",
            "description": (
                "Orders Binance checks against day-trading buying power: entry, exit or both; "
                "null when Binance did not report it."
            ),
        },
    )
    pdt_check: Mapped[str | None] = mapped_column(
        String(8),
        nullable=True,
        info={
            "label": "Pattern day-trader check",
            "description": (
                "Orders Binance checks against pattern-day-trader rules: entry, exit or both; "
                "null when Binance did not report it."
            ),
        },
    )
    fractional_trading: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Fractional trading",
            "description": (
                "Whether fractional-share orders are enabled; null when Binance did not report it."
            ),
        },
    )
    max_margin_multiplier: Mapped[str | None] = mapped_column(
        String(8),
        nullable=True,
        info={
            "label": "Maximum margin multiplier",
            "description": (
                "Highest margin multiplier the account configuration allows, such as 1 for no "
                "margin or 2; null when Binance did not report it."
            ),
        },
    )
    no_shorting: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Shorting disabled",
            "description": (
                "Whether the account configuration forbids short selling, making the account "
                "long-only; null when Binance did not report it."
            ),
        },
    )
    suspend_trade: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
        info={
            "label": "Trading suspended",
            "description": (
                "Whether the account configuration suspends new orders; null when Binance did not "
                "report it."
            ),
        },
    )
    trade_confirm_email: Mapped[str | None] = mapped_column(
        String(8),
        nullable=True,
        info={
            "label": "Trade confirmation emails",
            "description": (
                "Which trade confirmations Binance emails: all or none; null when Binance did not "
                "report it."
            ),
        },
    )
    max_options_trading_level: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        info={
            "label": "Maximum options level",
            "description": (
                "Highest options trading level the account holder wants enabled, from 0 to 3; "
                "null when Binance did not report it."
            ),
        },
    )
    raw_account_payload: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
        info={
            "label": "Raw account payload",
            "description": (
                "JSON object with the account and configuration records exactly as the Binance "
                "trading API returned them; null when they were not captured."
            ),
        },
    )


def _indexes(name):
    return markets_table_args(
        name,
        Index(None, "account_unique_identifier", unique=True),
        Index(None, "binance_account_id", unique=True),
        Index(None, "api_key_fingerprint"),
        Index(None, "owner_gateway_uid", "owner_user_uid"),
    )


class SpotAccountDetails(
    _AccountColumns, ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, ProjectBase
):
    __project_storage_concept__ = "acct_spot"
    __metatable_identifier__ = "BinanceSpotAccountDetailsV2"
    __metatable_description__ = (
        "Registered Binance spot accounts, encrypted keys and current balances."
    )
    __table_args__ = _indexes(__metatable_identifier__)


class UsdmAccountDetails(
    _AccountColumns, ProjectStorageNameMixin, BinanceMarketsMetaTableMixin, ProjectBase
):
    __project_storage_concept__ = "acct_usdm"
    __metatable_identifier__ = "BinanceUsdmAccountDetails"
    __metatable_description__ = (
        "Registered Binance USD-M accounts, encrypted keys and current balances."
    )
    __table_args__ = _indexes(__metatable_identifier__)


ProviderAccountDetails = SpotAccountDetails if FAMILY == "spot" else UsdmAccountDetails


def family_account_filter(account_uid_column):
    """Match only registrations of this API or Job's family, in the same SQL statement."""
    from sqlalchemy import select

    return account_uid_column.in_(select(ProviderAccountDetails.account_uid))


for _account_table in (SpotAccountDetails, UsdmAccountDetails):
    for _balance_column in ACCOUNT_BALANCE_NUMERIC_COLUMNS:
        setattr(
            _account_table,
            _balance_column,
            mapped_column(
                _balance_column,
                _MONEY,
                nullable=True,
                info={
                    "label": _ACCOUNT_BALANCE_INFO[_balance_column][0],
                    "description": (
                        f"{_ACCOUNT_BALANCE_INFO[_balance_column][1]}, in the account currency, at "
                        "the snapshot time; null when Binance did not report it."
                    ),
                },
            ),
        )
del _balance_column


def project_account_models() -> list[type]:
    """Project-owned account MetaTables (for the migration provider + runtime attach)."""
    from binance_connectors.account.key_requests import AccountKeyRequestTable

    return [SpotAccountDetails, UsdmAccountDetails, AccountKeyRequestTable]


__all__ = [
    "ACCOUNT_BALANCE_NUMERIC_COLUMNS",
    "ProviderAccountDetails",
    "project_account_models",
]
