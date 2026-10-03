"""Repair environments stamped at 0007 before the complete schema was applied.

Revision ID: 0008
Revises: 0007
Create Date: 2026-09-11 11:58:04.366931

"""

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, Sequence[str], None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


BARS_TABLE = "binance_connectors__bars_configuration"
PORTFOLIO_CONFIGURATION_TABLE = (
    "binance_connectors__market_cap_portfolio_configuration"
)
SIGNAL_CONFIGURATION_TABLE = "binance_connectors__market_cap_signal_configuration"
DEFAULT_BARS_CONFIGURATION_UID = uuid.UUID("644d7cb6-8bcc-5ce9-8e25-672084ae8232")


def _column_names(bind: sa.Connection, table_name: str) -> set[str]:
    return {column["name"] for column in sa.inspect(bind).get_columns(table_name)}


def _uid_parameter(bind: sa.Connection, value: uuid.UUID | str) -> uuid.UUID | str:
    """Bind a uid the way its ``sa.Uuid`` column stores it.

    PostgreSQL receives the value unchanged. SQLite (the MetaTables local runtime) stores
    ``sa.Uuid`` as 32-character hex text, and its driver cannot bind ``uuid.UUID``.
    """
    if bind.dialect.name == "sqlite":
        return uuid.UUID(str(value)).hex
    return value


def upgrade() -> None:
    """Reconcile the physical schema with the schema already declared by 0007."""
    bind = op.get_bind()
    table_names = set(sa.inspect(bind).get_table_names())

    if BARS_TABLE not in table_names:
        op.create_table(
            BARS_TABLE,
            sa.Column("uid", sa.Uuid(), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("bar_kind", sa.String(length=32), nullable=False),
            sa.Column("frequency_id", sa.String(length=16), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "bar_kind = 'trade_time'",
                name=op.f(
                    "ck__binance_connectors__bars_configuration__trade_ti_36514ffdd2"
                ),
            ),
            sa.CheckConstraint(
                "frequency_id = '1d'",
                name=op.f(
                    "ck__binance_connectors__bars_configuration__daily_bars_only"
                ),
            ),
            sa.PrimaryKeyConstraint(
                "uid", name=op.f("pk__binance_connectors__bars_configuration")
            ),
            info={
                "namespace": "binance-connectors",
                "identifier": "binance-connectors.BinanceBarsConfiguration",
                "markets_storage_app": "binance_connectors",
            },
        )
        op.create_index(
            op.f("ix__binance_connectors__bars_configuration__enabled"),
            BARS_TABLE,
            ["enabled"],
            unique=False,
        )
        op.create_index(
            op.f("ix__binance_connectors__bars_configuration__name"),
            BARS_TABLE,
            ["name"],
            unique=False,
        )
        op.create_index(
            op.f(
                "uix__binance_connectors__bars_configuration__bar_kin_fa7af0e3f7"
            ),
            BARS_TABLE,
            ["bar_kind", "frequency_id"],
            unique=True,
        )

    bars_configuration_uid = bind.execute(
        sa.text(
            f"SELECT uid FROM {BARS_TABLE} "
            "WHERE bar_kind = 'trade_time' AND frequency_id = '1d' LIMIT 1"
        )
    ).scalar_one_or_none()
    if bars_configuration_uid is None:
        bars_configuration_uid = DEFAULT_BARS_CONFIGURATION_UID
        bind.execute(
            sa.text(
                f"INSERT INTO {BARS_TABLE} "
                "(uid, name, description, enabled, bar_kind, frequency_id, "
                "created_at, updated_at) VALUES "
                "(:uid, 'Binance daily trade bars', "
                "'Canonical daily Binance trade-time bars configuration', "
                "TRUE, 'trade_time', '1d', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"uid": _uid_parameter(bind, bars_configuration_uid)},
        )

    portfolio_columns = _column_names(bind, PORTFOLIO_CONFIGURATION_TABLE)
    if "bars_configuration_uid" not in portfolio_columns:
        op.add_column(
            PORTFOLIO_CONFIGURATION_TABLE,
            sa.Column("bars_configuration_uid", sa.Uuid(), nullable=True),
        )
        bind.execute(
            sa.text(
                f"UPDATE {PORTFOLIO_CONFIGURATION_TABLE} "
                "SET bars_configuration_uid = :uid "
                "WHERE bars_configuration_uid IS NULL"
            ),
            {"uid": _uid_parameter(bind, bars_configuration_uid)},
        )
        op.alter_column(
            PORTFOLIO_CONFIGURATION_TABLE,
            "bars_configuration_uid",
            existing_type=sa.Uuid(),
            nullable=False,
        )

    portfolio_inspector = sa.inspect(bind)
    portfolio_indexes = {
        index["name"]
        for index in portfolio_inspector.get_indexes(PORTFOLIO_CONFIGURATION_TABLE)
    }
    bars_index_name = op.f(
        "ix__binance_connectors__market_cap_portfolio_configu_9fbde01f6c"
    )
    if bars_index_name not in portfolio_indexes:
        op.create_index(
            bars_index_name,
            PORTFOLIO_CONFIGURATION_TABLE,
            ["bars_configuration_uid"],
            unique=False,
        )

    foreign_key_names = {
        foreign_key["name"]
        for foreign_key in sa.inspect(bind).get_foreign_keys(
            PORTFOLIO_CONFIGURATION_TABLE
        )
    }
    bars_foreign_key_name = op.f(
        "fk__binance_connectors__market_cap_portfolio_configu_564c9849b8"
    )
    if bars_foreign_key_name not in foreign_key_names:
        op.create_foreign_key(
            bars_foreign_key_name,
            PORTFOLIO_CONFIGURATION_TABLE,
            BARS_TABLE,
            ["bars_configuration_uid"],
            ["uid"],
            ondelete="RESTRICT",
        )

    portfolio_columns = _column_names(bind, PORTFOLIO_CONFIGURATION_TABLE)
    if "source_bars_time_index_meta_table_uid" in portfolio_columns:
        op.drop_column(
            PORTFOLIO_CONFIGURATION_TABLE,
            "source_bars_time_index_meta_table_uid",
        )

    signal_columns = _column_names(bind, SIGNAL_CONFIGURATION_TABLE)
    if "market_cap_time_index_meta_table_uid" in signal_columns:
        op.drop_column(
            SIGNAL_CONFIGURATION_TABLE,
            "market_cap_time_index_meta_table_uid",
        )


def downgrade() -> None:
    """Keep the 0007 target schema; this revision only repairs deployment drift."""
