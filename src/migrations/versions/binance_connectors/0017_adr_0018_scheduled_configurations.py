"""ADR 0018 scheduled flag on signal and portfolio configurations

Revision ID: 0017
Revises: 0016
Create Date: 2026-10-04

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: Union[str, Sequence[str], None] = "0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONFIGURATION_TABLES = (
    "binance_connectors__market_cap_signal_configuration",
    "binance_connectors__market_cap_portfolio_configuration",
)


def upgrade() -> None:
    """Include every existing configuration in its Job's scheduled run.

    The server default stays: the release still serving during the rollout inserts rows
    without the column (revision 0010 records the same rule).
    """
    for table_name in CONFIGURATION_TABLES:
        op.add_column(
            table_name,
            sa.Column("scheduled", sa.Boolean(), nullable=False, server_default=sa.true()),
        )


def downgrade() -> None:
    """Remove the scheduled flag."""
    for table_name in reversed(CONFIGURATION_TABLES):
        op.drop_column(table_name, "scheduled")
