"""derive derived universe cardinality

Revision ID: 0016
Revises: 0015
Create Date: 2026-09-13 19:31:24.739015

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0016'
down_revision: Union[str, Sequence[str], None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Remove the redundant Derived Universe cardinality input."""

    op.drop_index(
        op.f("uix__binance_connectors__derived_universe__source_un_53adf105b6"),
        table_name="binance_connectors__derived_universe",
    )
    op.create_index(
        op.f("uix__binance_connectors__derived_universe__source_un_ecbd7360b4"),
        "binance_connectors__derived_universe",
        ["source_universe_uid", "target_type", "valuation_quote_asset_uid"],
        unique=True,
    )
    if op.get_bind().dialect.name == "sqlite":
        # PostgreSQL drops the column's CHECK constraint together with the column. The SQLite
        # batch copy recreates every named CHECK constraint, so drop this one explicitly first.
        op.drop_constraint(
            op.f("ck__binance_connectors__derived_universe__valid_target_size"),
            "binance_connectors__derived_universe",
            type_="check",
        )
    op.drop_column("binance_connectors__derived_universe", "target_size")


def downgrade() -> None:
    """Restore cardinality from active materialized mappings."""

    table_name = "binance_connectors__derived_universe"
    mapping_table_name = "binance_connectors__derived_universe_mapping"
    op.add_column(
        table_name,
        sa.Column("target_size", sa.Integer(), nullable=True),
    )
    if op.get_bind().dialect.name == "sqlite":
        # The MetaTables local runtime: SQLite has no GREATEST or ``::`` cast. Its two-argument
        # MAX is the scalar maximum, and COUNT(*) is already an integer.
        restore_target_size = f"""
            UPDATE {table_name} AS derived
            SET target_size = MAX(
                1,
                (
                    SELECT COUNT(*)
                    FROM {mapping_table_name} AS mapping
                    WHERE mapping.derived_universe_uid = derived.uid
                      AND mapping.is_active
                )
            )
            """
    else:
        restore_target_size = f"""
            UPDATE {table_name} AS derived
            SET target_size = GREATEST(
                1,
                (
                    SELECT COUNT(*)::integer
                    FROM {mapping_table_name} AS mapping
                    WHERE mapping.derived_universe_uid = derived.uid
                      AND mapping.is_active
                )
            )
            """
    op.execute(sa.text(restore_target_size))
    op.alter_column(
        table_name,
        "target_size",
        existing_type=sa.Integer(),
        nullable=False,
    )
    op.create_check_constraint(
        op.f("ck__binance_connectors__derived_universe__valid_target_size"),
        table_name,
        "target_size between 1 and 2000",
    )
    op.drop_index(
        op.f("uix__binance_connectors__derived_universe__source_un_ecbd7360b4"),
        table_name=table_name,
    )
    op.create_index(
        op.f("uix__binance_connectors__derived_universe__source_un_53adf105b6"),
        table_name,
        [
            "source_universe_uid",
            "target_type",
            "valuation_quote_asset_uid",
            "target_size",
        ],
        unique=True,
    )
