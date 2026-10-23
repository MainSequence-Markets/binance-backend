"""ADR 0021 application-encrypted Binance account credentials

Revision ID: 0018
Revises: 0017
Create Date: 2026-10-24

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: Union[str, Sequence[str], None] = "0017"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACCOUNT_DETAIL_TABLES = (
    "binance_connectors__acct_spot",
    "binance_connectors__acct_usdm",
)


def upgrade() -> None:
    """Add the credential columns to both account detail tables.

    ``api_key`` and ``api_secret`` are ``EncryptedString`` columns in the model (MetaTables ADR
    0025): plain ``TEXT`` here, holding envelopes the application seals under the
    ``BINANCE_CONNECTORS_DATA_KEY`` Secret. The migration never needs that Secret. Every column is
    nullable, so the release still serving keeps inserting rows without them (ADR 0020, rule 5);
    the one-off credential Job fills them afterwards.
    """
    for table_name in ACCOUNT_DETAIL_TABLES:
        op.add_column(table_name, sa.Column("api_key", sa.Text(), nullable=True))
        op.add_column(table_name, sa.Column("api_secret", sa.Text(), nullable=True))
        op.add_column(
            table_name,
            sa.Column("credentials_updated_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.add_column(
            table_name,
            sa.Column("credentials_updated_by_user_uid", sa.String(length=64), nullable=True),
        )


def downgrade() -> None:
    """Drop the credential columns; the sealed values are lost with them."""
    for table_name in reversed(ACCOUNT_DETAIL_TABLES):
        op.drop_column(table_name, "credentials_updated_by_user_uid")
        op.drop_column(table_name, "credentials_updated_at")
        op.drop_column(table_name, "api_secret")
        op.drop_column(table_name, "api_key")
