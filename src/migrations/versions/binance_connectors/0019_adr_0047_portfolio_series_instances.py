"""ADR 0047 portfolio series instances and configuration series storage

Revision ID: 0019
Revises: 0018
Create Date: 2026-10-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: Union[str, Sequence[str], None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONFIGURATION_TABLES = (
    "binance_connectors__market_cap_signal_configuration",
    "binance_connectors__market_cap_portfolio_configuration",
)


def upgrade() -> None:
    """Create this connector's instances of the ms-markets portfolio contracts (ms-markets ADR 0047).

    Six tables in the binance-connectors namespace, each ``binance_connectors__<contract>__main``
    with the contract's columns, foreign keys to the Markets registries and unique grain index:
    portfolio values, portfolio weights, signal weights, rebalance state, calendar events and the
    position-aware event ledger. The foreign keys reference Markets tables by physical name; the
    migration attaches nothing in ``mainsequence.markets``.

    ``series_storage`` records where each signal and portfolio configuration writes. Existing rows
    get ``markets`` (the core tables, where their history is) and keep it until
    ``binance-connectors portfolio move-series`` copies the history; the release still serving
    inserts rows without the column and gets the same default.
    """
    op.create_table('binance_connectors__portfoliosts__main',
    sa.Column('time_index', sa.DateTime(timezone=True), nullable=False),
    sa.Column('portfolio_identifier', sa.String(length=255), nullable=False),
    sa.Column('close', sa.Float(), nullable=True),
    sa.Column('return', sa.Float(), nullable=True),
    sa.Column('calculated_close', sa.Float(), nullable=True),
    sa.Column('close_time', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['portfolio_identifier'], ['ms_markets__portfolio.unique_identifier'], name=op.f('fk__binance_connectors__portfoliosts__main__portfoli_37fbd61a0b'), ondelete='RESTRICT'),
    info={'namespace': 'binance-connectors', 'identifier': 'binance-connectors.PortfoliosTS.main', 'markets_storage_app': 'binance_connectors'}
    )
    op.create_index('uix__binance_connectors__portfoliosts__main__time_in_a773408904', 'binance_connectors__portfoliosts__main', ['time_index', 'portfolio_identifier'], unique=True)
    op.create_table('binance_connectors__portfolioweightsts__main',
    sa.Column('time_index', sa.DateTime(timezone=True), nullable=False),
    sa.Column('portfolio_identifier', sa.String(length=255), nullable=False),
    sa.Column('asset_identifier', sa.String(length=255), nullable=False),
    sa.Column('weight', sa.Float(), nullable=True),
    sa.Column('weight_before', sa.Float(), nullable=True),
    sa.Column('price_current', sa.Float(), nullable=True),
    sa.Column('price_before', sa.Float(), nullable=True),
    sa.Column('volume_current', sa.Float(), nullable=True),
    sa.Column('volume_before', sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(['asset_identifier'], ['ms_markets__asset.unique_identifier'], name=op.f('fk__binance_connectors__portfolioweightsts__main__as_7f70224a4f'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['portfolio_identifier'], ['ms_markets__portfolio.unique_identifier'], name=op.f('fk__binance_connectors__portfolioweightsts__main__po_f9fe676326'), ondelete='RESTRICT'),
    info={'namespace': 'binance-connectors', 'identifier': 'binance-connectors.PortfolioWeightsTS.main', 'markets_storage_app': 'binance_connectors'}
    )
    op.create_index('uix__binance_connectors__portfolioweightsts__main__t_71615b94c4', 'binance_connectors__portfolioweightsts__main', ['time_index', 'portfolio_identifier', 'asset_identifier'], unique=True)
    op.create_table('binance_connectors__signalweightsts__main',
    sa.Column('time_index', sa.DateTime(timezone=True), nullable=False),
    sa.Column('signal_uid', sa.String(length=255), nullable=False),
    sa.Column('asset_identifier', sa.String(length=255), nullable=False),
    sa.Column('signal_weight', sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(['asset_identifier'], ['ms_markets__asset.unique_identifier'], name=op.f('fk__binance_connectors__signalweightsts__main__asset_c065f98946'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['signal_uid'], ['ms_markets__signalmetadata.signal_uid'], name=op.f('fk__binance_connectors__signalweightsts__main__signa_2293180126'), ondelete='RESTRICT'),
    info={'namespace': 'binance-connectors', 'identifier': 'binance-connectors.SignalWeightsTS.main', 'markets_storage_app': 'binance_connectors'}
    )
    op.create_index('uix__binance_connectors__signalweightsts__main__time_e2c529375c', 'binance_connectors__signalweightsts__main', ['time_index', 'signal_uid', 'asset_identifier'], unique=True)
    op.create_table('binance_connectors__portfoliorebalancestatets__main',
    sa.Column('time_index', sa.DateTime(timezone=True), nullable=False),
    sa.Column('portfolio_identifier', sa.String(length=255), nullable=False),
    sa.Column('rebalance_intent_id', sa.String(length=64), nullable=False),
    sa.Column('asset_identifier', sa.String(length=255), nullable=False),
    sa.Column('target_signal_time_index', sa.DateTime(timezone=True), nullable=False),
    sa.Column('event_source', sa.String(length=255), nullable=False),
    sa.Column('execution_status', sa.String(length=32), nullable=False),
    sa.Column('target_weight', sa.Float(), nullable=False),
    sa.Column('weight_before', sa.Float(), nullable=False),
    sa.Column('weight_after', sa.Float(), nullable=False),
    sa.Column('executed_weight_delta', sa.Float(), nullable=False),
    sa.Column('remaining_weight_delta', sa.Float(), nullable=False),
    sa.Column('execution_price', sa.Float(), nullable=True),
    sa.Column('executed_quantity', sa.Float(), nullable=True),
    sa.Column('executed_notional', sa.Float(), nullable=True),
    sa.Column('observed_volume', sa.Float(), nullable=True),
    sa.Column('observed_available_liquidity', sa.Float(), nullable=True),
    sa.Column('strategy_state', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['asset_identifier'], ['ms_markets__asset.unique_identifier'], name=op.f('fk__binance_connectors__portfoliorebalancestatets__m_5e32491969'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['portfolio_identifier'], ['ms_markets__portfolio.unique_identifier'], name=op.f('fk__binance_connectors__portfoliorebalancestatets__m_6444e3b5b7'), ondelete='RESTRICT'),
    info={'namespace': 'binance-connectors', 'identifier': 'binance-connectors.PortfolioRebalanceStateTS.main', 'markets_storage_app': 'binance_connectors'}
    )
    op.create_index('uix__binance_connectors__portfoliorebalancestatets_2249712c95', 'binance_connectors__portfoliorebalancestatets__main', ['time_index', 'portfolio_identifier', 'rebalance_intent_id', 'asset_identifier'], unique=True)
    op.create_table('binance_connectors__portfoliocalendareventsts__main',
    sa.Column('time_index', sa.DateTime(timezone=True), nullable=False),
    sa.Column('calendar_identifier', sa.String(length=255), nullable=False),
    sa.Column('session_label', sa.String(length=64), nullable=False),
    sa.Column('event_type', sa.String(length=32), nullable=False),
    sa.Column('local_date', sa.String(length=10), nullable=False),
    sa.ForeignKeyConstraint(['calendar_identifier'], ['ms_markets__calendar.unique_identifier'], name=op.f('fk__binance_connectors__portfoliocalendareventsts__m_3122d00d08'), ondelete='RESTRICT'),
    info={'namespace': 'binance-connectors', 'identifier': 'binance-connectors.PortfolioCalendarEventsTS.main', 'markets_storage_app': 'binance_connectors'}
    )
    op.create_index('uix__binance_connectors__portfoliocalendareventsts_4e088b9fc4', 'binance_connectors__portfoliocalendareventsts__main', ['time_index', 'calendar_identifier', 'session_label', 'event_type'], unique=True)
    op.create_table('binance_connectors__portfolioeventledgerts__main',
    sa.Column('time_index', sa.DateTime(timezone=True), nullable=False),
    sa.Column('portfolio_identifier', sa.String(length=255), nullable=False),
    sa.Column('event_identifier', sa.String(length=64), nullable=False),
    sa.Column('event_revision', sa.String(length=64), nullable=False),
    sa.Column('record_identifier', sa.String(length=64), nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('event_type', sa.String(length=64), nullable=False),
    sa.Column('event_status', sa.String(length=32), nullable=False),
    sa.Column('phase', sa.String(length=32), nullable=False),
    sa.Column('event_sequence', sa.BigInteger(), nullable=False),
    sa.Column('record_sequence', sa.BigInteger(), nullable=False),
    sa.Column('event_record_count', sa.Integer(), nullable=False),
    sa.Column('event_digest', sa.String(length=64), nullable=False),
    sa.Column('source_identifier', sa.String(length=255), nullable=False),
    sa.Column('source_revision', sa.String(length=255), nullable=False),
    sa.Column('model_identifier', sa.String(length=255), nullable=False),
    sa.Column('model_version', sa.String(length=64), nullable=False),
    sa.Column('supersedes_event_revision', sa.String(length=64), nullable=True),
    sa.Column('causal_event_identifiers', sa.Text(), nullable=True),
    sa.Column('input_state_identifier', sa.String(length=64), nullable=False),
    sa.Column('ledger_state_identifier', sa.String(length=64), nullable=False),
    sa.Column('terms_version', sa.String(length=255), nullable=True),
    sa.Column('valuation_references', sa.Text(), nullable=False),
    sa.Column('record_kind', sa.String(length=32), nullable=False),
    sa.Column('position_identifier', sa.String(length=255), nullable=True),
    sa.Column('obligation_identifier', sa.String(length=255), nullable=True),
    sa.Column('state_identifier', sa.String(length=255), nullable=True),
    sa.Column('asset_identifier', sa.String(length=255), nullable=True),
    sa.Column('balance_role', sa.String(length=64), nullable=True),
    sa.Column('quantity_delta', sa.Float(), nullable=True),
    sa.Column('quantity_unit', sa.String(length=64), nullable=True),
    sa.Column('amount_delta', sa.Float(), nullable=True),
    sa.Column('amount_asset_identifier', sa.String(length=255), nullable=True),
    sa.Column('price', sa.Float(), nullable=True),
    sa.Column('price_asset_identifier', sa.String(length=255), nullable=True),
    sa.Column('eligible_quantity', sa.Float(), nullable=True),
    sa.Column('recognized_pnl', sa.Float(), nullable=True),
    sa.Column('nav_before', sa.Float(), nullable=True),
    sa.Column('nav_after', sa.Float(), nullable=True),
    sa.Column('valuation_asset_identifier', sa.String(length=255), nullable=True),
    sa.Column('state_schema_version', sa.Integer(), nullable=True),
    sa.Column('extension_payload', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['amount_asset_identifier'], ['ms_markets__asset.unique_identifier'], name=op.f('fk__binance_connectors__portfolioeventledgerts__main_279fb793a8'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['asset_identifier'], ['ms_markets__asset.unique_identifier'], name=op.f('fk__binance_connectors__portfolioeventledgerts__main_8e3e08272e'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['portfolio_identifier'], ['ms_markets__portfolio.unique_identifier'], name=op.f('fk__binance_connectors__portfolioeventledgerts__main_64f3737f52'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['price_asset_identifier'], ['ms_markets__asset.unique_identifier'], name=op.f('fk__binance_connectors__portfolioeventledgerts__main_70dfc9e01c'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['valuation_asset_identifier'], ['ms_markets__asset.unique_identifier'], name=op.f('fk__binance_connectors__portfolioeventledgerts__main_ee236ccd75'), ondelete='RESTRICT'),
    info={'namespace': 'binance-connectors', 'identifier': 'binance-connectors.PortfolioEventLedgerTS.main', 'markets_storage_app': 'binance_connectors'}
    )
    op.create_index('uix__binance_connectors__portfolioeventledgerts__mai_50ec6293d0', 'binance_connectors__portfolioeventledgerts__main', ['time_index', 'portfolio_identifier', 'event_identifier', 'event_revision', 'record_identifier'], unique=True)
    for table_name in CONFIGURATION_TABLES:
        op.add_column(
            table_name,
            sa.Column(
                "series_storage", sa.String(length=16), nullable=False, server_default="markets"
            ),
        )


def downgrade() -> None:
    """Drop the configuration column and the six instances; their rows are lost with them."""
    for table_name in reversed(CONFIGURATION_TABLES):
        op.drop_column(table_name, "series_storage")
    op.drop_index('uix__binance_connectors__portfolioeventledgerts__mai_50ec6293d0', table_name='binance_connectors__portfolioeventledgerts__main')
    op.drop_table('binance_connectors__portfolioeventledgerts__main')
    op.drop_index('uix__binance_connectors__portfoliocalendareventsts_4e088b9fc4', table_name='binance_connectors__portfoliocalendareventsts__main')
    op.drop_table('binance_connectors__portfoliocalendareventsts__main')
    op.drop_index('uix__binance_connectors__portfoliorebalancestatets_2249712c95', table_name='binance_connectors__portfoliorebalancestatets__main')
    op.drop_table('binance_connectors__portfoliorebalancestatets__main')
    op.drop_index('uix__binance_connectors__signalweightsts__main__time_e2c529375c', table_name='binance_connectors__signalweightsts__main')
    op.drop_table('binance_connectors__signalweightsts__main')
    op.drop_index('uix__binance_connectors__portfolioweightsts__main__t_71615b94c4', table_name='binance_connectors__portfolioweightsts__main')
    op.drop_table('binance_connectors__portfolioweightsts__main')
    op.drop_index('uix__binance_connectors__portfoliosts__main__time_in_a773408904', table_name='binance_connectors__portfoliosts__main')
    op.drop_table('binance_connectors__portfoliosts__main')
