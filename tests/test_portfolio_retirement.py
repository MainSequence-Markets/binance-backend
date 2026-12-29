"""Deleting a portfolio retires its ms-markets Portfolio (issue #33, ADR 0027).

Only its owner ends it through the API and the Agent; the CLI ends any portfolio for the operator.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch


def test_forgetting_a_signals_assets_is_one_delete() -> None:
    from binance_connectors.portfolios import signal_assets

    statements = []
    with (
        patch.object(signal_assets, "_start_runtime", return_value=SimpleNamespace(context="c")),
        patch(
            "msm.repositories.base.compile_markets_statement",
            side_effect=lambda statement, **kwargs: (
                statements.append((statement, kwargs)) or statement
            ),
        ),
        patch("msm.repositories.base.execute_markets_operation") as execute,
    ):
        signal_assets.forget_signal_assets("signal-a")

    [(statement, kwargs)] = statements
    assert kwargs["operation"] == "delete"
    assert "DELETE FROM binance_v2__signal_asset" in str(statement)
    execute.assert_called_once()
