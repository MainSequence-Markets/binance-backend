"""Drop the unused Markets-namespace InterpolatedPrices table revision 0003 created

Revision ID: 0021
Revises: 0020
Create Date: 2026-10-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: Union[str, Sequence[str], None] = "0020"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "mt_mainsequence_markets_148efbdaf80ddd1a885101baac661659"
UNIQUE_INDEX = "uix__mt_mainsequence_markets_148efbdaf80ddd1a885101b_0883837849"


def upgrade() -> None:
    """Drop the ``InterpolatedPrices`` table revision 0003 created in ``mainsequence.markets``.

    It comes from an older ms-markets naming scheme; neither this release nor the release
    deployed before it reads or writes it. The table revision 0005 created
    (``ms_markets__interpolated_prices__t_66cf0aee4febe30f``) is still written by the deployed
    release, so a later revision drops it once this release runs in every Environment.
    """
    op.drop_index(UNIQUE_INDEX, table_name=TABLE)
    op.drop_table(TABLE)


def downgrade() -> None:
    """Recreate the table exactly as revision 0003 did."""
    op.create_table(
        TABLE,
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("asset_identifier", sa.String(length=255), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("open", sa.Float(), nullable=True),
        sa.Column("high", sa.Float(), nullable=True),
        sa.Column("low", sa.Float(), nullable=True),
        sa.Column("close", sa.Float(), nullable=True),
        sa.Column("volume", sa.Float(), nullable=True),
        sa.Column("trade_count", sa.Float(), nullable=True),
        sa.Column("vwap", sa.Float(), nullable=True),
        sa.Column("interpolated", sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(
            ["asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__mt_mainsequence_markets_148efbdaf80ddd1a885101ba_d999f0cb05"),
            ondelete="RESTRICT",
        ),
        info={
            "markets_storage_app": "ms_markets",
            "namespace": "mainsequence.markets",
            "identifier": "InterpolatedPricesTS",
        },
    )
    op.create_index(UNIQUE_INDEX, TABLE, ["time_index", "asset_identifier"], unique=True)
