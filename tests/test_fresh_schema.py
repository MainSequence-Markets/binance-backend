"""Exercise the actual empty-install revision and compare it with every declared table."""

import importlib

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from binance_connectors.migrations import METADATA, PROJECT_TABLE_NAMES
from metatables import EncryptedString


def test_install_from_an_empty_schema():
    revision = importlib.import_module(
        "binance_connectors.migrations.versions.binance_connectors.0001_initial"
    )
    assert revision.down_revision is None
    with sa.create_engine("sqlite://").begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            revision.upgrade()
        inspector = sa.inspect(connection)
        assert set(inspector.get_table_names()) == set(METADATA.tables) == set(PROJECT_TABLE_NAMES)
        for table in METADATA.tables.values():
            assert {col["name"] for col in inspector.get_columns(table.name)} == set(table.c.keys())
            assert {idx["name"] for idx in inspector.get_indexes(table.name)} == {
                idx.name for idx in table.indexes
            }
        for family in ("spot", "usdm"):
            account = METADATA.tables["binance_v2__acct_" + family]
            for field in ("api_key", "api_secret"):
                assert isinstance(account.c[field].type, EncryptedString)
        columns = inspector.get_columns("binance_v2__portfolio_configuration")
        for field in ("account_uid", "signal_definition_uid"):
            assert not next(col["nullable"] for col in columns if col["name"] == field)


def test_alembic_second_install_has_no_pending_steps():
    from pathlib import Path

    from alembic.script import ScriptDirectory

    from binance_connectors import migrations

    root = Path(migrations.__file__).parent
    scripts = ScriptDirectory(
        str(root), version_locations=[str(root / "versions" / "binance_connectors")]
    )
    assert scripts.get_heads() == ["0001"]
    ran = []

    def upgrade(current, context):
        steps = scripts._upgrade_revs("head", current)
        ran.append(len(steps))
        return steps

    with sa.create_engine("sqlite://").begin() as connection:
        for _ in range(2):
            context = MigrationContext.configure(
                connection,
                opts={"fn": upgrade, "version_table": "binance_v2__alembic_version"},
            )
            with Operations.context(context):
                context.run_migrations()
            assert context.get_current_heads() == ("0001",)
    assert ran == [1, 0]
