from __future__ import annotations

import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from binance_connectors.cli.main import build_parser, main


class CliTests(unittest.TestCase):
    def test_asset_register_passes_registered_account_uid_to_plan(self) -> None:
        plan = SimpleNamespace(
            openfigi_unmatched_symbols=[],
            warnings_by_symbol={},
            summary=lambda: {},
        )
        resolution = SimpleNamespace(summary=lambda: {})
        with (
            patch("binance_connectors.runtime.start_markets_engine"),
            patch(
                "binance_connectors.cli.asset.build_binance_instrument_registration_plan",
                return_value=plan,
            ) as build_plan,
            patch(
                "binance_connectors.cli.asset.resolve_binance_instrument_registration_plan",
                return_value=resolution,
            ),
        ):
            exit_code = main(
                [
                    "asset",
                    "register",
                    "--account-uid",
                    "account-uid",
                    "--symbols",
                    "AAPL",
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(build_plan.call_args.kwargs["account_uid"], "account-uid")

    def test_only_the_provided_weights_portfolio_commands_remain(self) -> None:
        # ADR 0027: one kind of portfolio, from provided weights; no universe, source or signal.
        parser = build_parser()
        top_level = next(
            action.choices for action in parser._actions if getattr(action, "choices", None)
        )
        self.assertEqual(
            set(top_level),
            {"asset", "market-data", "account", "holdings", "portfolio"},
        )
        portfolio_commands = next(
            action.choices
            for action in top_level["portfolio"]._actions
            if getattr(action, "choices", None)
        )
        # ADR 0028 adds the `adopt` rollout; still no command creates a portfolio or gives weights.
        # ADR 0029 removes `prepare-interpolated-prices`: the migration Job creates those tables.
        self.assertEqual(
            set(portfolio_commands),
            {"list", "get", "delete", "run", "runs", "rebalance"},
        )
        for command in (
            ["universe-source", "list"],
            ["universe", "list"],
            ["signal", "list"],
            ["portfolio", "create", "--name", "P", "--signal-configuration-uid", "s"],
        ):
            with (
                self.subTest(command=command[:2]),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                main(command)

    def test_bar_configuration_create_calls_shared_crud(self) -> None:
        row = SimpleNamespace(
            model_dump=lambda mode=None: {"uid": "configuration-uid", "asset_source": "assets"}
        )
        with patch(
            "binance_connectors.market_data.create_bar_configuration", return_value=row
        ) as create:
            exit_code = main(
                [
                    "market-data",
                    "bar-configuration",
                    "create",
                    "--name",
                    "Daily holdings",
                    "--account-uid",
                    "account-uid",
                    "--asset-source",
                    "assets",
                    "--asset-uids",
                    "asset-1,asset-2",
                    "--frequency",
                    "1d",
                    "--feed",
                    "spot",
                    "--adjustment",
                    "raw",
                ]
            )
        self.assertEqual(exit_code, 0)
        create.assert_called_once_with(
            name="Daily holdings",
            description=None,
            account_uid="account-uid",
            asset_source="assets",
            asset_uids=["asset-1", "asset-2"],
            frequency_id="1d",
            feed="spot",
            adjustment="raw",
            enabled=True,
            scheduled=True,
        )


if __name__ == "__main__":
    unittest.main()
