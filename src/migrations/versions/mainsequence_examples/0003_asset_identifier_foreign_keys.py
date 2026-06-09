"""asset identifier foreign key for Binance market-cap storage

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-09 16:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ASSET_TABLE = "ms_markets__asset__mainsequence_examples"
_ASSET_IDENTIFIER_COLUMN = "asset_identifier"
_ASSET_UNIQUE_IDENTIFIER_COLUMN = "unique_identifier"

_FOREIGN_KEY = {
    "name": "fk__binance_connectors__mktcap_1d__asset_identifier",
    "source_table": "binance_connectors__mktcap_1d__mainsequence_examples",
}


def _matching_foreign_key_name(
    inspector: sa.Inspector,
    *,
    source_table: str,
    expected_name: str,
) -> str | None:
    for foreign_key in inspector.get_foreign_keys(source_table):
        constrained_columns = foreign_key.get("constrained_columns") or []
        referred_columns = foreign_key.get("referred_columns") or []
        referred_table = foreign_key.get("referred_table")
        name = foreign_key.get("name")
        if name == expected_name:
            return str(name)
        if (
            constrained_columns == [_ASSET_IDENTIFIER_COLUMN]
            and referred_table == _ASSET_TABLE
            and referred_columns == [_ASSET_UNIQUE_IDENTIFIER_COLUMN]
        ):
            return str(name or expected_name)
    return None


def upgrade() -> None:
    """Upgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if _matching_foreign_key_name(
        inspector,
        source_table=_FOREIGN_KEY["source_table"],
        expected_name=_FOREIGN_KEY["name"],
    ):
        return
    op.create_foreign_key(
        _FOREIGN_KEY["name"],
        _FOREIGN_KEY["source_table"],
        _ASSET_TABLE,
        [_ASSET_IDENTIFIER_COLUMN],
        [_ASSET_UNIQUE_IDENTIFIER_COLUMN],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    foreign_key_name = _matching_foreign_key_name(
        inspector,
        source_table=_FOREIGN_KEY["source_table"],
        expected_name=_FOREIGN_KEY["name"],
    )
    if foreign_key_name is None:
        return
    op.drop_constraint(
        foreign_key_name,
        _FOREIGN_KEY["source_table"],
        type_="foreignkey",
    )
