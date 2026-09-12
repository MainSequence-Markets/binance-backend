"""Keep safe defaults during rolling Universe API deployment.

Revision ID: 0010
Revises: 0009
Create Date: 2026-09-11

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: Union[str, Sequence[str], None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


UNIVERSE_SOURCE_TABLE = "binance_connectors__universe_source"
EMPTY_EXCLUSIONS_HASH = (
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
)


def upgrade() -> None:
    """Allow older API processes to create sources during a rolling deployment."""
    op.alter_column(
        UNIVERSE_SOURCE_TABLE,
        "excluded_currency_symbols",
        existing_type=sa.JSON(),
        server_default=sa.text("'[]'"),
    )
    op.alter_column(
        UNIVERSE_SOURCE_TABLE,
        "excluded_currency_symbols_hash",
        existing_type=sa.String(length=64),
        server_default=EMPTY_EXCLUSIONS_HASH,
    )


def downgrade() -> None:
    """Return to the strict post-0009 schema."""
    op.alter_column(
        UNIVERSE_SOURCE_TABLE,
        "excluded_currency_symbols_hash",
        existing_type=sa.String(length=64),
        server_default=None,
    )
    op.alter_column(
        UNIVERSE_SOURCE_TABLE,
        "excluded_currency_symbols",
        existing_type=sa.JSON(),
        server_default=None,
    )
