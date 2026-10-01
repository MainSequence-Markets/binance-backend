"""ADR 0014 first-class Derived Universe bridge.

Revision ID: 0015
Revises: 0014
Create Date: 2026-09-13

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: Union[str, Sequence[str], None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DERIVED_TABLE = "binance_connectors__derived_universe"
MAPPING_TABLE = "binance_connectors__derived_universe_mapping"
SIGNAL_TABLE = "binance_connectors__market_cap_signal_configuration"
OLD_UNIVERSE_INDEX = (
    "uix__binance_connectors__market_cap_signal_configura_ab486ff410"
)
UNIVERSE_INDEX = "ix__binance_connectors__market_cap_signal_configurat_7acd08957b"
DERIVED_SIGNAL_INDEX = (
    "uix__binance_connectors__market_cap_signal_configura_86dc7a7f8c"
)


def upgrade() -> None:
    """Persist derived membership identity and bridge mapping evidence."""

    op.create_table(
        DERIVED_TABLE,
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("source_universe_uid", sa.Uuid(), nullable=False),
        sa.Column("target_type", sa.String(length=32), nullable=False),
        sa.Column("valuation_quote_asset_uid", sa.Uuid(), nullable=True),
        sa.Column("target_size", sa.Integer(), nullable=False),
        sa.Column("asset_category_uid", sa.Uuid(), nullable=False),
        sa.Column("is_locked", sa.Boolean(), nullable=False),
        sa.Column("last_materialized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "target_type in ('base_currency', 'usdm_perpetual')",
            name=op.f(
                "ck__binance_connectors__derived_universe__supported_target_type"
            ),
        ),
        sa.CheckConstraint(
            "target_size between 1 and 2000",
            name=op.f("ck__binance_connectors__derived_universe__valid_target_size"),
        ),
        sa.CheckConstraint(
            "target_type != 'usdm_perpetual' or valuation_quote_asset_uid is not null",
            name=op.f("ck__binance_connectors__derived_universe__future_quote_required"),
        ),
        sa.CheckConstraint(
            "target_type != 'base_currency' or valuation_quote_asset_uid is null",
            name=op.f(
                "ck__binance_connectors__derived_universe__base_curre_9d3c72b88c"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["source_universe_uid"],
            ["binance_connectors__asset_universe.uid"],
            name=op.f("fk__binance_connectors__derived_universe__source_uni_403233b336"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["valuation_quote_asset_uid"],
            ["ms_markets__asset.uid"],
            name=op.f("fk__binance_connectors__derived_universe__valuation_47ca7e4726"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["asset_category_uid"],
            ["ms_markets__assetcategory.uid"],
            name=op.f("fk__binance_connectors__derived_universe__asset_cate_8d19e75e26"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "uid", name=op.f("pk__binance_connectors__derived_universe")
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.DerivedUniverse",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "ix__binance_connectors__derived_universe__source_universe_uid",
        DERIVED_TABLE,
        ["source_universe_uid"],
        unique=False,
    )
    op.create_index(
        "ix__binance_connectors__derived_universe__target_type",
        DERIVED_TABLE,
        ["target_type"],
        unique=False,
    )
    op.create_index(
        "ix__binance_connectors__derived_universe__is_locked",
        DERIVED_TABLE,
        ["is_locked"],
        unique=False,
    )
    op.create_index(
        "uix__binance_connectors__derived_universe__asset_category_uid",
        DERIVED_TABLE,
        ["asset_category_uid"],
        unique=True,
    )
    op.create_index(
        "uix__binance_connectors__derived_universe__source_un_53adf105b6",
        DERIVED_TABLE,
        ["source_universe_uid", "target_type", "valuation_quote_asset_uid", "target_size"],
        unique=True,
    )
    op.create_table(
        MAPPING_TABLE,
        sa.Column("uid", sa.Uuid(), nullable=False),
        sa.Column("derived_universe_uid", sa.Uuid(), nullable=False),
        sa.Column("source_asset_identifier", sa.String(length=255), nullable=False),
        sa.Column("target_asset_identifier", sa.String(length=255), nullable=False),
        sa.Column("provider_rank", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("binance_symbol", sa.String(length=64), nullable=True),
        sa.Column("contract_size", sa.Float(), nullable=True),
        sa.Column("quantity_step", sa.Float(), nullable=True),
        sa.Column("contract_unit", sa.String(length=32), nullable=True),
        sa.Column("settlement_asset_identifier", sa.String(length=255), nullable=True),
        sa.Column("execution_terms_revision", sa.String(length=64), nullable=True),
        sa.Column("selected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "provider_rank > 0",
            name=op.f(
                "ck__binance_connectors__derived_universe_mapping__po_a4922a35d8"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["derived_universe_uid"],
            [f"{DERIVED_TABLE}.uid"],
            name=op.f(
                "fk__binance_connectors__derived_universe_mapping__de_6aed346c6a"
            ),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f(
                "fk__binance_connectors__derived_universe_mapping__so_a86a41cd0c"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f(
                "fk__binance_connectors__derived_universe_mapping__ta_819c588830"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["settlement_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f(
                "fk__binance_connectors__derived_universe_mapping__se_7ba839ce9b"
            ),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "uid", name=op.f("pk__binance_connectors__derived_universe_mapping")
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.DerivedUniverseMapping",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "ix__binance_connectors__derived_universe_mapping__de_0fe70f9b77",
        MAPPING_TABLE,
        ["derived_universe_uid"],
        unique=False,
    )
    op.create_index(
        "ix__binance_connectors__derived_universe_mapping__de_e8773fc5b5",
        MAPPING_TABLE,
        ["derived_universe_uid", "is_active"],
        unique=False,
    )
    op.create_index(
        "uix__binance_connectors__derived_universe_mapping__d_0602705c85",
        MAPPING_TABLE,
        ["derived_universe_uid", "source_asset_identifier"],
        unique=True,
    )
    op.create_index(
        "uix__binance_connectors__derived_universe_mapping__d_b978857868",
        MAPPING_TABLE,
        ["derived_universe_uid", "target_asset_identifier"],
        unique=True,
    )
    op.add_column(
        SIGNAL_TABLE,
        sa.Column("derived_universe_uid", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk__binance_connectors__market_cap_signal_configurat_89d44bf3b7"),
        SIGNAL_TABLE,
        DERIVED_TABLE,
        ["derived_universe_uid"],
        ["uid"],
        ondelete="RESTRICT",
    )
    op.drop_index(OLD_UNIVERSE_INDEX, table_name=SIGNAL_TABLE)
    op.create_index(UNIVERSE_INDEX, SIGNAL_TABLE, ["universe_uid"], unique=False)
    op.create_index(
        DERIVED_SIGNAL_INDEX,
        SIGNAL_TABLE,
        ["derived_universe_uid"],
        unique=True,
    )


def downgrade() -> None:
    """Restore legacy signal uniqueness and remove Derived Universe storage."""

    op.drop_index(DERIVED_SIGNAL_INDEX, table_name=SIGNAL_TABLE)
    op.drop_index(UNIVERSE_INDEX, table_name=SIGNAL_TABLE)
    op.create_index(OLD_UNIVERSE_INDEX, SIGNAL_TABLE, ["universe_uid"], unique=True)
    op.drop_constraint(
        op.f("fk__binance_connectors__market_cap_signal_configurat_89d44bf3b7"),
        SIGNAL_TABLE,
        type_="foreignkey",
    )
    op.drop_column(SIGNAL_TABLE, "derived_universe_uid")
    op.drop_index(
        "uix__binance_connectors__derived_universe_mapping__d_b978857868",
        table_name=MAPPING_TABLE,
    )
    op.drop_index(
        "uix__binance_connectors__derived_universe_mapping__d_0602705c85",
        table_name=MAPPING_TABLE,
    )
    op.drop_index(
        "ix__binance_connectors__derived_universe_mapping__de_e8773fc5b5",
        table_name=MAPPING_TABLE,
    )
    op.drop_index(
        "ix__binance_connectors__derived_universe_mapping__de_0fe70f9b77",
        table_name=MAPPING_TABLE,
    )
    op.drop_table(MAPPING_TABLE)
    op.drop_index(
        "uix__binance_connectors__derived_universe__source_un_53adf105b6",
        table_name=DERIVED_TABLE,
    )
    op.drop_index(
        "uix__binance_connectors__derived_universe__asset_category_uid",
        table_name=DERIVED_TABLE,
    )
    op.drop_index(
        "ix__binance_connectors__derived_universe__is_locked",
        table_name=DERIVED_TABLE,
    )
    op.drop_index(
        "ix__binance_connectors__derived_universe__target_type",
        table_name=DERIVED_TABLE,
    )
    op.drop_index(
        "ix__binance_connectors__derived_universe__source_universe_uid",
        table_name=DERIVED_TABLE,
    )
    op.drop_table(DERIVED_TABLE)
