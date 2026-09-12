"""Add explicit currency exclusions to Universe sources.

Revision ID: 0009
Revises: 0008
Create Date: 2026-09-11

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: Union[str, Sequence[str], None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


UNIVERSE_SOURCE_TABLE = "binance_connectors__universe_source"
OLD_UNIQUE_INDEX = (
    "uix__binance_connectors__universe_source__source_kin_be3ed9bb74"
)
NEW_UNIQUE_INDEX = (
    "uix__binance_connectors__universe_source__source_kin_5e40f033c5"
)
EMPTY_EXCLUSIONS_HASH = (
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
)


def upgrade() -> None:
    """Persist normalized explicit currency exclusions on Universe sources."""
    op.add_column(
        UNIVERSE_SOURCE_TABLE,
        sa.Column(
            "excluded_currency_symbols",
            sa.JSON(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
    )
    op.add_column(
        UNIVERSE_SOURCE_TABLE,
        sa.Column(
            "excluded_currency_symbols_hash",
            sa.String(length=64),
            server_default=EMPTY_EXCLUSIONS_HASH,
            nullable=False,
        ),
    )
    op.drop_index(OLD_UNIQUE_INDEX, table_name=UNIVERSE_SOURCE_TABLE)
    op.create_index(
        NEW_UNIQUE_INDEX,
        UNIVERSE_SOURCE_TABLE,
        [
            "source_kind",
            "provider",
            "top_n",
            "denomination",
            "exclude_stablecoins",
            "excluded_currency_symbols_hash",
        ],
        unique=True,
    )
    op.alter_column(
        UNIVERSE_SOURCE_TABLE,
        "excluded_currency_symbols",
        existing_type=sa.JSON(),
        server_default=None,
    )
    op.alter_column(
        UNIVERSE_SOURCE_TABLE,
        "excluded_currency_symbols_hash",
        existing_type=sa.String(length=64),
        server_default=None,
    )


def downgrade() -> None:
    """Remove explicit exclusions and restore the original source identity."""
    op.drop_index(NEW_UNIQUE_INDEX, table_name=UNIVERSE_SOURCE_TABLE)
    op.create_index(
        OLD_UNIQUE_INDEX,
        UNIVERSE_SOURCE_TABLE,
        ["source_kind", "provider", "top_n", "denomination", "exclude_stablecoins"],
        unique=True,
    )
    op.drop_column(UNIVERSE_SOURCE_TABLE, "excluded_currency_symbols_hash")
    op.drop_column(UNIVERSE_SOURCE_TABLE, "excluded_currency_symbols")
