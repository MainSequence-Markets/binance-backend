"""The cascading and nulling foreign keys keep the actions that revisions 0001 to 0016 declare.

MetaTables 0.1.17 registers such keys, and from 0.1.18 write on a table depends only on that table's
own grants, so they stay as declared, the keys into ms-markets tables included (ADR 0016).
"""

from __future__ import annotations

from src.migrations.registry import metatable_provider_models

# (table, column, referred table, ON DELETE)
CASCADING_AND_NULLING_KEYS = {
    ("binance_connectors__acct_spot", "account_uid", "ms_markets__account", "CASCADE"),
    ("binance_connectors__acct_usdm", "account_uid", "ms_markets__account", "CASCADE"),
    ("binance_connectors__asset_char", "asset_uid", "ms_markets__asset", "CASCADE"),
    (
        "binance_connectors__market_cap_portfolio_configuration",
        "portfolio_uid",
        "ms_markets__portfolio",
        "SET NULL",
    ),
    (
        "binance_connectors__derived_universe_mapping",
        "derived_universe_uid",
        "binance_connectors__derived_universe",
        "CASCADE",
    ),
}


def test_models_keep_the_cascading_and_nulling_foreign_keys() -> None:
    declared = {
        (model.__table__.name, key.parent.name, key.column.table.name, key.ondelete)
        for model in metatable_provider_models()
        for key in model.__table__.foreign_keys
    }

    assert CASCADING_AND_NULLING_KEYS <= declared
