"""ADR 0014 portfolio exposure and initial NAV

Revision ID: 0012
Revises: 0011
Create Date: 2026-09-12

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: Union[str, Sequence[str], None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PORTFOLIO_CONFIGURATION_TABLE = (
    "binance_connectors__market_cap_portfolio_configuration"
)


def upgrade() -> None:
    """Add explicit spot/futures exposure semantics without changing legacy rows."""
    op.add_column(
        PORTFOLIO_CONFIGURATION_TABLE,
        sa.Column(
            "exposure_type",
            sa.String(length=32),
            nullable=False,
            server_default="spot_currency",
        ),
    )
    op.add_column(
        PORTFOLIO_CONFIGURATION_TABLE,
        sa.Column("initial_nav", sa.Float(), nullable=True),
    )
    op.create_check_constraint(
        op.f(
            "ck__binance_connectors__market_cap_portfolio_configu_"
            "supported_exposure_type"
        ),
        PORTFOLIO_CONFIGURATION_TABLE,
        "exposure_type in ('spot_currency', 'usdm_perpetual')",
    )
    op.create_check_constraint(
        op.f(
            "ck__binance_connectors__market_cap_portfolio_configu_"
            "positive_initial_nav"
        ),
        PORTFOLIO_CONFIGURATION_TABLE,
        "initial_nav is null or initial_nav > 0",
    )
    op.create_check_constraint(
        op.f(
            "ck__binance_connectors__market_cap_portfolio_configu_"
            "futures_initial_nav_required"
        ),
        PORTFOLIO_CONFIGURATION_TABLE,
        "exposure_type != 'usdm_perpetual' or initial_nav is not null",
    )


def downgrade() -> None:
    """Remove the additive ADR 0014 portfolio fields."""
    op.drop_constraint(
        op.f(
            "ck__binance_connectors__market_cap_portfolio_configu_"
            "futures_initial_nav_required"
        ),
        PORTFOLIO_CONFIGURATION_TABLE,
        type_="check",
    )
    op.drop_constraint(
        op.f(
            "ck__binance_connectors__market_cap_portfolio_configu_"
            "positive_initial_nav"
        ),
        PORTFOLIO_CONFIGURATION_TABLE,
        type_="check",
    )
    op.drop_constraint(
        op.f(
            "ck__binance_connectors__market_cap_portfolio_configu_"
            "supported_exposure_type"
        ),
        PORTFOLIO_CONFIGURATION_TABLE,
        type_="check",
    )
    op.drop_column(PORTFOLIO_CONFIGURATION_TABLE, "initial_nav")
    op.drop_column(PORTFOLIO_CONFIGURATION_TABLE, "exposure_type")
