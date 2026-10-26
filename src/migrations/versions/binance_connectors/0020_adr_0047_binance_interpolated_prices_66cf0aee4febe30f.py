"""ADR 0047 binance interpolated prices 66cf0aee4febe30f

Revision ID: 0020
Revises: 0019
Create Date: 2026-10-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: Union[str, Sequence[str], None] = "0019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create this connector's copy of the InterpolatedPrices table revision 0005 created.

    Revision 0005 created ``ms_markets__interpolated_prices__t_66cf0aee4febe30f`` in the
    ``mainsequence.markets`` namespace for the Environment whose 1d trade-time bars produce the
    identity suffix ``66cf0aee4febe30f``. The storage now lives in this connector's namespace
    (ms-markets ADR 0047): same columns, grain index and identity suffix, under the
    ``binance_connectors`` app. ``src.portfolios.interpolated_prices_migration:migration``
    registers it in that Environment; elsewhere the table exists unregistered, like 0005's.
    Nothing is copied into it: the first run rebuilds the interpolated prices from this
    connector's bars. The deployed release still writes 0005's table, which a later revision
    drops once this release runs in every Environment.
    """
    op.create_table(
        "binance_connectors__interpolated_prices__t_66cf0aee4febe30f",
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
            name=op.f("fk__binance_connectors__interpolated_prices__t_66cf0_dc18ab92a0"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.InterpolatedPricesTS.66cf0aee4febe30f",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "uix__binance_connectors__interpolated_prices__t_66cf_3c51bc50a1",
        "binance_connectors__interpolated_prices__t_66cf0aee4febe30f",
        ["time_index", "asset_identifier"],
        unique=True,
    )


def downgrade() -> None:
    """Drop this connector's copy; the Markets copy from revision 0005 is untouched."""
    op.drop_index(
        "uix__binance_connectors__interpolated_prices__t_66cf_3c51bc50a1",
        table_name="binance_connectors__interpolated_prices__t_66cf0aee4febe30f",
    )
    op.drop_table("binance_connectors__interpolated_prices__t_66cf0aee4febe30f")
