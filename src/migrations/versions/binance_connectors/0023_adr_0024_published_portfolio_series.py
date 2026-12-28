"""ADR 0024 published portfolio series and the tables of the ledger engine

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-28

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: Union[str, Sequence[str], None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Move the portfolio tables to ms-markets 6 (docs/adr/0024).

    - A portfolio's weights and values are published to Markets by its run, so their two
      instances from revision 0019 are dropped.
    - The rebalance state, calendar events, event ledger and marks the earlier engine wrote are
      not the ledger engine's. Their tables are dropped and new ones created under other names,
      because MetaTables keeps a table's progress when a migration deletes its rows, and a run
      would then skip what it has to compute again. Every row is recomputed by the next run of
      its portfolio.
    - The interpolated prices are keyed by the bars table's name instead of its MetaTable UID, so
      this one revision creates them in every Environment. Revision 0020's table is dropped; its
      rows are recomputed from the bars.

    The signal weights are kept: they are observations nothing can compute again.
    """
    op.create_table(
        "binance_connectors__interpolatedpricests__cbfe79d41bcedb52",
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
            name=op.f("fk__binance_connectors__interpolatedpricests__cbfe79_6cf7045bb8"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.InterpolatedPricesTS.cbfe79d41bcedb52",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "uix__binance_connectors__interpolatedpricests__cbfe7_0edbb779e0",
        "binance_connectors__interpolatedpricests__cbfe79d41bcedb52",
        ["time_index", "asset_identifier"],
        unique=True,
    )
    op.create_table(
        "binance_connectors__portfoliocalendareventsts__engine",
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("calendar_identifier", sa.String(length=255), nullable=False),
        sa.Column("session_label", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("local_date", sa.String(length=10), nullable=False),
        sa.ForeignKeyConstraint(
            ["calendar_identifier"],
            ["ms_markets__calendar.unique_identifier"],
            name=op.f("fk__binance_connectors__portfoliocalendareventsts__e_f977527356"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.PortfolioCalendarEventsTS.engine",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "uix__binance_connectors__portfoliocalendareventsts_40f5b03da1",
        "binance_connectors__portfoliocalendareventsts__engine",
        ["time_index", "calendar_identifier", "session_label", "event_type"],
        unique=True,
    )
    op.create_table(
        "binance_connectors__portfolioeventledgerts__engine",
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("portfolio_identifier", sa.String(length=255), nullable=False),
        sa.Column("event_identifier", sa.String(length=64), nullable=False),
        sa.Column("event_revision", sa.String(length=64), nullable=False),
        sa.Column("record_identifier", sa.String(length=64), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("event_status", sa.String(length=32), nullable=False),
        sa.Column("phase", sa.String(length=32), nullable=False),
        sa.Column("event_sequence", sa.BigInteger(), nullable=False),
        sa.Column("record_sequence", sa.BigInteger(), nullable=False),
        sa.Column("event_record_count", sa.Integer(), nullable=False),
        sa.Column("event_digest", sa.String(length=64), nullable=False),
        sa.Column("source_identifier", sa.String(length=255), nullable=False),
        sa.Column("source_revision", sa.String(length=255), nullable=False),
        sa.Column("model_identifier", sa.String(length=255), nullable=False),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("supersedes_event_revision", sa.String(length=64), nullable=True),
        sa.Column("causal_event_identifiers", sa.Text(), nullable=True),
        sa.Column("input_state_identifier", sa.String(length=64), nullable=False),
        sa.Column("ledger_state_identifier", sa.String(length=64), nullable=False),
        sa.Column("terms_version", sa.String(length=255), nullable=True),
        sa.Column("valuation_references", sa.Text(), nullable=False),
        sa.Column("record_kind", sa.String(length=32), nullable=False),
        sa.Column("position_identifier", sa.String(length=255), nullable=True),
        sa.Column("obligation_identifier", sa.String(length=255), nullable=True),
        sa.Column("state_identifier", sa.String(length=255), nullable=True),
        sa.Column("asset_identifier", sa.String(length=255), nullable=True),
        sa.Column("balance_role", sa.String(length=64), nullable=True),
        sa.Column("quantity_delta", sa.Float(), nullable=True),
        sa.Column("quantity_unit", sa.String(length=64), nullable=True),
        sa.Column("amount_delta", sa.Float(), nullable=True),
        sa.Column("amount_asset_identifier", sa.String(length=255), nullable=True),
        sa.Column("price", sa.Float(), nullable=True),
        sa.Column("price_asset_identifier", sa.String(length=255), nullable=True),
        sa.Column("eligible_quantity", sa.Float(), nullable=True),
        sa.Column("recognized_pnl", sa.Float(), nullable=True),
        sa.Column("nav_before", sa.Float(), nullable=True),
        sa.Column("nav_after", sa.Float(), nullable=True),
        sa.Column("valuation_asset_identifier", sa.String(length=255), nullable=True),
        sa.Column("state_schema_version", sa.Integer(), nullable=True),
        sa.Column("extension_payload", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["amount_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__engi_1d38a051f8"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__engi_cf54845a8b"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["portfolio_identifier"],
            ["ms_markets__portfolio.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__engi_9c7a348418"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["price_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__engi_405d34ac4d"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["valuation_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__engi_0d5ba19991"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.PortfolioEventLedgerTS.engine",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "ix__binance_connectors__portfolioeventledgerts__engi_0dd04bd6dc",
        "binance_connectors__portfolioeventledgerts__engine",
        ["portfolio_identifier", "time_index"],
        unique=False,
    )
    op.create_index(
        "uix__binance_connectors__portfolioeventledgerts__eng_1a45080bf8",
        "binance_connectors__portfolioeventledgerts__engine",
        [
            "time_index",
            "portfolio_identifier",
            "event_identifier",
            "event_revision",
            "record_identifier",
        ],
        unique=True,
    )
    op.create_table(
        "binance_connectors__portfoliorebalancestatets__engine",
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("portfolio_identifier", sa.String(length=255), nullable=False),
        sa.Column("rebalance_intent_id", sa.String(length=64), nullable=False),
        sa.Column("asset_identifier", sa.String(length=255), nullable=False),
        sa.Column("target_signal_time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_source", sa.String(length=255), nullable=False),
        sa.Column("execution_status", sa.String(length=32), nullable=False),
        sa.Column("target_weight", sa.Float(), nullable=False),
        sa.Column("weight_before", sa.Float(), nullable=False),
        sa.Column("weight_after", sa.Float(), nullable=False),
        sa.Column("executed_weight_delta", sa.Float(), nullable=False),
        sa.Column("remaining_weight_delta", sa.Float(), nullable=False),
        sa.Column("execution_price", sa.Float(), nullable=True),
        sa.Column("executed_quantity", sa.Float(), nullable=True),
        sa.Column("executed_notional", sa.Float(), nullable=True),
        sa.Column("observed_volume", sa.Float(), nullable=True),
        sa.Column("observed_available_liquidity", sa.Float(), nullable=True),
        sa.Column("strategy_state", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfoliorebalancestatets__e_7d18b55aa4"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["portfolio_identifier"],
            ["ms_markets__portfolio.unique_identifier"],
            name=op.f("fk__binance_connectors__portfoliorebalancestatets__e_5879b050b2"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.PortfolioRebalanceStateTS.engine",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "ix__binance_connectors__portfoliorebalancestatets__e_b7dced9d64",
        "binance_connectors__portfoliorebalancestatets__engine",
        ["portfolio_identifier", "time_index"],
        unique=False,
    )
    op.create_index(
        "uix__binance_connectors__portfoliorebalancestatets_2b9081824d",
        "binance_connectors__portfoliorebalancestatets__engine",
        ["time_index", "portfolio_identifier", "rebalance_intent_id", "asset_identifier"],
        unique=True,
    )
    op.create_table(
        "binance_connectors__usdm_mark_1d",
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("asset_identifier", sa.String(length=255), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("price_asset_identifier", sa.String(length=255), nullable=False),
        sa.Column("source_revision", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__usdm_mark_1d__asset_identifi_728980c41b"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["price_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__usdm_mark_1d__price_asset_id_80be1cd525"),
            ondelete="RESTRICT",
        ),
        info={
            "markets_storage_app": "binance_connectors",
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.BinanceUsdmMarkTS",
        },
    )
    op.create_index(
        "uix__binance_connectors__usdm_mark_1d__time_index__a_b4becd0272",
        "binance_connectors__usdm_mark_1d",
        ["time_index", "asset_identifier"],
        unique=True,
    )
    op.drop_index(
        "uix__binance_connectors__portfoliosts__main__time_in_a773408904",
        table_name="binance_connectors__portfoliosts__main",
    )
    op.drop_table("binance_connectors__portfoliosts__main")
    op.drop_index(
        "uix__binance_connectors__portfolioweightsts__main__t_71615b94c4",
        table_name="binance_connectors__portfolioweightsts__main",
    )
    op.drop_table("binance_connectors__portfolioweightsts__main")
    op.drop_index(
        "uix__binance_connectors__portfoliorebalancestatets_2249712c95",
        table_name="binance_connectors__portfoliorebalancestatets__main",
    )
    op.drop_table("binance_connectors__portfoliorebalancestatets__main")
    op.drop_index(
        "uix__binance_connectors__portfoliocalendareventsts_4e088b9fc4",
        table_name="binance_connectors__portfoliocalendareventsts__main",
    )
    op.drop_table("binance_connectors__portfoliocalendareventsts__main")
    op.drop_index(
        "uix__binance_connectors__portfolioeventledgerts__mai_50ec6293d0",
        table_name="binance_connectors__portfolioeventledgerts__main",
    )
    op.drop_table("binance_connectors__portfolioeventledgerts__main")
    op.drop_index(
        "uix__binance_connectors__interpolated_prices__t_66cf_3c51bc50a1",
        table_name="binance_connectors__interpolated_prices__t_66cf0aee4febe30f",
    )
    op.drop_table("binance_connectors__interpolated_prices__t_66cf0aee4febe30f")
    op.drop_index(
        "uix__binance_connectors__portfolio_mark_1d__time_ind_5bdffb5b84",
        table_name="binance_connectors__portfolio_mark_1d",
    )
    op.drop_table("binance_connectors__portfolio_mark_1d")


def downgrade() -> None:
    """Recreate the earlier tables empty, and drop the new ones with their rows."""
    op.drop_index(
        "uix__binance_connectors__usdm_mark_1d__time_index__a_b4becd0272",
        table_name="binance_connectors__usdm_mark_1d",
    )
    op.drop_table("binance_connectors__usdm_mark_1d")
    op.drop_index(
        "uix__binance_connectors__portfoliorebalancestatets_2b9081824d",
        table_name="binance_connectors__portfoliorebalancestatets__engine",
    )
    op.drop_index(
        "ix__binance_connectors__portfoliorebalancestatets__e_b7dced9d64",
        table_name="binance_connectors__portfoliorebalancestatets__engine",
    )
    op.drop_table("binance_connectors__portfoliorebalancestatets__engine")
    op.drop_index(
        "uix__binance_connectors__portfolioeventledgerts__eng_1a45080bf8",
        table_name="binance_connectors__portfolioeventledgerts__engine",
    )
    op.drop_index(
        "ix__binance_connectors__portfolioeventledgerts__engi_0dd04bd6dc",
        table_name="binance_connectors__portfolioeventledgerts__engine",
    )
    op.drop_table("binance_connectors__portfolioeventledgerts__engine")
    op.drop_index(
        "uix__binance_connectors__portfoliocalendareventsts_40f5b03da1",
        table_name="binance_connectors__portfoliocalendareventsts__engine",
    )
    op.drop_table("binance_connectors__portfoliocalendareventsts__engine")
    op.drop_index(
        "uix__binance_connectors__interpolatedpricests__cbfe7_0edbb779e0",
        table_name="binance_connectors__interpolatedpricests__cbfe79d41bcedb52",
    )
    op.drop_table("binance_connectors__interpolatedpricests__cbfe79d41bcedb52")
    op.create_table(
        "binance_connectors__portfolio_mark_1d",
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
        "uix__binance_connectors__portfolio_mark_1d__time_ind_5bdffb5b84",
        "binance_connectors__portfolio_mark_1d",
        ["time_index", "asset_identifier"],
        unique=True,
    )
    op.create_table(
        "binance_connectors__portfoliosts__main",
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("portfolio_identifier", sa.String(length=255), nullable=False),
        sa.Column("close", sa.Float(), nullable=True),
        sa.Column("return", sa.Float(), nullable=True),
        sa.Column("calculated_close", sa.Float(), nullable=True),
        sa.Column("close_time", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["portfolio_identifier"],
            ["ms_markets__portfolio.unique_identifier"],
            name=op.f("fk__binance_connectors__portfoliosts__main__portfoli_37fbd61a0b"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.PortfoliosTS.main",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "uix__binance_connectors__portfoliosts__main__time_in_a773408904",
        "binance_connectors__portfoliosts__main",
        ["time_index", "portfolio_identifier"],
        unique=True,
    )
    op.create_table(
        "binance_connectors__portfolioweightsts__main",
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("portfolio_identifier", sa.String(length=255), nullable=False),
        sa.Column("asset_identifier", sa.String(length=255), nullable=False),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("weight_before", sa.Float(), nullable=True),
        sa.Column("price_current", sa.Float(), nullable=True),
        sa.Column("price_before", sa.Float(), nullable=True),
        sa.Column("volume_current", sa.Float(), nullable=True),
        sa.Column("volume_before", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(
            ["asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioweightsts__main__as_7f70224a4f"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["portfolio_identifier"],
            ["ms_markets__portfolio.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioweightsts__main__po_f9fe676326"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.PortfolioWeightsTS.main",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "uix__binance_connectors__portfolioweightsts__main__t_71615b94c4",
        "binance_connectors__portfolioweightsts__main",
        ["time_index", "portfolio_identifier", "asset_identifier"],
        unique=True,
    )
    op.create_table(
        "binance_connectors__portfoliorebalancestatets__main",
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("portfolio_identifier", sa.String(length=255), nullable=False),
        sa.Column("rebalance_intent_id", sa.String(length=64), nullable=False),
        sa.Column("asset_identifier", sa.String(length=255), nullable=False),
        sa.Column("target_signal_time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_source", sa.String(length=255), nullable=False),
        sa.Column("execution_status", sa.String(length=32), nullable=False),
        sa.Column("target_weight", sa.Float(), nullable=False),
        sa.Column("weight_before", sa.Float(), nullable=False),
        sa.Column("weight_after", sa.Float(), nullable=False),
        sa.Column("executed_weight_delta", sa.Float(), nullable=False),
        sa.Column("remaining_weight_delta", sa.Float(), nullable=False),
        sa.Column("execution_price", sa.Float(), nullable=True),
        sa.Column("executed_quantity", sa.Float(), nullable=True),
        sa.Column("executed_notional", sa.Float(), nullable=True),
        sa.Column("observed_volume", sa.Float(), nullable=True),
        sa.Column("observed_available_liquidity", sa.Float(), nullable=True),
        sa.Column("strategy_state", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfoliorebalancestatets__m_5e32491969"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["portfolio_identifier"],
            ["ms_markets__portfolio.unique_identifier"],
            name=op.f("fk__binance_connectors__portfoliorebalancestatets__m_6444e3b5b7"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.PortfolioRebalanceStateTS.main",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "uix__binance_connectors__portfoliorebalancestatets_2249712c95",
        "binance_connectors__portfoliorebalancestatets__main",
        ["time_index", "portfolio_identifier", "rebalance_intent_id", "asset_identifier"],
        unique=True,
    )
    op.create_table(
        "binance_connectors__portfoliocalendareventsts__main",
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("calendar_identifier", sa.String(length=255), nullable=False),
        sa.Column("session_label", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("local_date", sa.String(length=10), nullable=False),
        sa.ForeignKeyConstraint(
            ["calendar_identifier"],
            ["ms_markets__calendar.unique_identifier"],
            name=op.f("fk__binance_connectors__portfoliocalendareventsts__m_3122d00d08"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.PortfolioCalendarEventsTS.main",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "uix__binance_connectors__portfoliocalendareventsts_4e088b9fc4",
        "binance_connectors__portfoliocalendareventsts__main",
        ["time_index", "calendar_identifier", "session_label", "event_type"],
        unique=True,
    )
    op.create_table(
        "binance_connectors__portfolioeventledgerts__main",
        sa.Column("time_index", sa.DateTime(timezone=True), nullable=False),
        sa.Column("portfolio_identifier", sa.String(length=255), nullable=False),
        sa.Column("event_identifier", sa.String(length=64), nullable=False),
        sa.Column("event_revision", sa.String(length=64), nullable=False),
        sa.Column("record_identifier", sa.String(length=64), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("event_status", sa.String(length=32), nullable=False),
        sa.Column("phase", sa.String(length=32), nullable=False),
        sa.Column("event_sequence", sa.BigInteger(), nullable=False),
        sa.Column("record_sequence", sa.BigInteger(), nullable=False),
        sa.Column("event_record_count", sa.Integer(), nullable=False),
        sa.Column("event_digest", sa.String(length=64), nullable=False),
        sa.Column("source_identifier", sa.String(length=255), nullable=False),
        sa.Column("source_revision", sa.String(length=255), nullable=False),
        sa.Column("model_identifier", sa.String(length=255), nullable=False),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("supersedes_event_revision", sa.String(length=64), nullable=True),
        sa.Column("causal_event_identifiers", sa.Text(), nullable=True),
        sa.Column("input_state_identifier", sa.String(length=64), nullable=False),
        sa.Column("ledger_state_identifier", sa.String(length=64), nullable=False),
        sa.Column("terms_version", sa.String(length=255), nullable=True),
        sa.Column("valuation_references", sa.Text(), nullable=False),
        sa.Column("record_kind", sa.String(length=32), nullable=False),
        sa.Column("position_identifier", sa.String(length=255), nullable=True),
        sa.Column("obligation_identifier", sa.String(length=255), nullable=True),
        sa.Column("state_identifier", sa.String(length=255), nullable=True),
        sa.Column("asset_identifier", sa.String(length=255), nullable=True),
        sa.Column("balance_role", sa.String(length=64), nullable=True),
        sa.Column("quantity_delta", sa.Float(), nullable=True),
        sa.Column("quantity_unit", sa.String(length=64), nullable=True),
        sa.Column("amount_delta", sa.Float(), nullable=True),
        sa.Column("amount_asset_identifier", sa.String(length=255), nullable=True),
        sa.Column("price", sa.Float(), nullable=True),
        sa.Column("price_asset_identifier", sa.String(length=255), nullable=True),
        sa.Column("eligible_quantity", sa.Float(), nullable=True),
        sa.Column("recognized_pnl", sa.Float(), nullable=True),
        sa.Column("nav_before", sa.Float(), nullable=True),
        sa.Column("nav_after", sa.Float(), nullable=True),
        sa.Column("valuation_asset_identifier", sa.String(length=255), nullable=True),
        sa.Column("state_schema_version", sa.Integer(), nullable=True),
        sa.Column("extension_payload", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["amount_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__main_279fb793a8"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__main_8e3e08272e"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["portfolio_identifier"],
            ["ms_markets__portfolio.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__main_64f3737f52"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["price_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__main_70dfc9e01c"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["valuation_asset_identifier"],
            ["ms_markets__asset.unique_identifier"],
            name=op.f("fk__binance_connectors__portfolioeventledgerts__main_ee236ccd75"),
            ondelete="RESTRICT",
        ),
        info={
            "namespace": "binance-connectors",
            "identifier": "binance-connectors.PortfolioEventLedgerTS.main",
            "markets_storage_app": "binance_connectors",
        },
    )
    op.create_index(
        "uix__binance_connectors__portfolioeventledgerts__mai_50ec6293d0",
        "binance_connectors__portfolioeventledgerts__main",
        [
            "time_index",
            "portfolio_identifier",
            "event_identifier",
            "event_revision",
            "record_identifier",
        ],
        unique=True,
    )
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
