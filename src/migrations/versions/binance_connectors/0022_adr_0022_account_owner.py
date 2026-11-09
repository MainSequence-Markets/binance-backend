"""ADR 0022 account owner pair on both account detail tables

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-09

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: Union[str, Sequence[str], None] = "0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Table name -> the name the model gives the index on the owner pair.
OWNER_INDEXES = {
    "binance_connectors__acct_spot": "ix__binance_connectors__acct_spot__owner_gateway_uid_32b23b09f0",
    "binance_connectors__acct_usdm": "ix__binance_connectors__acct_usdm__owner_gateway_uid_23ee48744e",
}


def upgrade() -> None:
    """Add the account owner pair and fill it from the key author (ADR 0022).

    Both columns are nullable, so the release still serving keeps inserting rows without them
    (ADR 0020, rule 5). A row whose key author is known takes that author as its owner,
    ``(uid, uid)``, a workload User included; a row without an author, or without stored keys
    (a removed account), keeps a null owner until it is registered again. Operators review the
    hosted owners once in each Environment.
    """
    for table_name, index_name in OWNER_INDEXES.items():
        op.add_column(table_name, sa.Column("owner_gateway_uid", sa.String(length=64), nullable=True))
        op.add_column(table_name, sa.Column("owner_user_uid", sa.String(length=255), nullable=True))
        op.create_index(index_name, table_name, ["owner_gateway_uid", "owner_user_uid"])
        op.execute(
            sa.text(
                f"UPDATE {table_name} "
                "SET owner_gateway_uid = credentials_updated_by_user_uid, "
                "owner_user_uid = credentials_updated_by_user_uid "
                "WHERE owner_user_uid IS NULL "
                "AND credentials_updated_by_user_uid IS NOT NULL "
                "AND api_key IS NOT NULL"
            )
        )


def downgrade() -> None:
    """Remove the account owner pair."""
    for table_name, index_name in reversed(OWNER_INDEXES.items()):
        op.drop_index(index_name, table_name=table_name)
        op.drop_column(table_name, "owner_user_uid")
        op.drop_column(table_name, "owner_gateway_uid")
