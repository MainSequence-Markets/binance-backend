"""Rename the Universe lifecycle gate from active to locked.

Revision ID: 0014
Revises: 0013
Create Date: 2026-09-13 13:50:24.418706

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0014"
down_revision: Union[str, Sequence[str], None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UNIVERSE_TABLE = "binance_connectors__asset_universe"
ACTIVE_INDEX = "ix__binance_connectors__asset_universe__is_active"
LOCKED_INDEX = "ix__binance_connectors__asset_universe__is_locked"


def upgrade() -> None:
    """Preserve every lifecycle value while changing its name and polarity."""
    op.drop_index(ACTIVE_INDEX, table_name=UNIVERSE_TABLE)
    op.alter_column(
        UNIVERSE_TABLE,
        "is_active",
        new_column_name="is_locked",
        existing_type=sa.Boolean(),
        existing_nullable=False,
    )
    op.execute(sa.text(f"UPDATE {UNIVERSE_TABLE} SET is_locked = NOT is_locked"))
    op.create_index(LOCKED_INDEX, UNIVERSE_TABLE, ["is_locked"], unique=False)


def downgrade() -> None:
    """Restore the former active name and polarity without losing state."""
    op.drop_index(LOCKED_INDEX, table_name=UNIVERSE_TABLE)
    op.execute(sa.text(f"UPDATE {UNIVERSE_TABLE} SET is_locked = NOT is_locked"))
    op.alter_column(
        UNIVERSE_TABLE,
        "is_locked",
        new_column_name="is_active",
        existing_type=sa.Boolean(),
        existing_nullable=False,
    )
    op.create_index(ACTIVE_INDEX, UNIVERSE_TABLE, ["is_active"], unique=False)
