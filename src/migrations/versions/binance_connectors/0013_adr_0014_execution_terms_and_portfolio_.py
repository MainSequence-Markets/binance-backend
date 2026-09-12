"""ADR 0014 execution terms and portfolio marks

Revision ID: 0013
Revises: 0012
Create Date: 2026-09-12 20:03:07.960537

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: Union[str, Sequence[str], None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ASSET_CHARACTERISTICS_TABLE = "binance_connectors__asset_char"
PORTFOLIO_MARK_TABLE = "binance_connectors__portfolio_mark_1d"
PORTFOLIO_MARK_INDEX = "uix__binance_connectors__portfolio_mark_1d__time_ind_5bdffb5b84"


def upgrade() -> None:
    """Persist executable terms and create canonical accounting marks."""
    op.add_column(
        ASSET_CHARACTERISTICS_TABLE,
        sa.Column("quantity_step", sa.String(length=64), nullable=True),
    )
    op.add_column(
        ASSET_CHARACTERISTICS_TABLE,
        sa.Column(
            "execution_terms_revision",
            sa.String(length=64),
            nullable=True,
        ),
    )
    op.create_table(
        PORTFOLIO_MARK_TABLE,
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "asset_identifier",
            sa.String(length=255),
            nullable=False,
        ),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column(
            "price_asset_identifier",
            sa.String(length=255),
            nullable=False,
        ),
        sa.Column(
            "source_revision",
            sa.String(length=64),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolio_mark_1d__asset_ide_7c54eec96c"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["price_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolio_mark_1d__price_ass_144b032b99"),
            ondelete="RESTRICT",
        ),
        info={
            "markets_storage_app": "binance_connectors",
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.BinancePortfolioMarkTS",
        },
    )
    op.create_index(
        PORTFOLIO_MARK_INDEX,
        PORTFOLIO_MARK_TABLE,
        ["time_index", "asset_identifier"],
        unique=True,
    )


def downgrade() -> None:
    """Remove the accounting marks and executable sidecar terms."""
    op.drop_index(PORTFOLIO_MARK_INDEX, table_name=PORTFOLIO_MARK_TABLE)
    op.drop_table(PORTFOLIO_MARK_TABLE)
    op.drop_column(
        ASSET_CHARACTERISTICS_TABLE,
        "execution_terms_revision",
    )
    op.drop_column(ASSET_CHARACTERISTICS_TABLE, "quantity_step")
