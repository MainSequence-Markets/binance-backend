from __future__ import annotations

import io
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from src.categories.market_cap import USDM_FUTURE_ASSET_CLASS as CATEGORY_USDM_FUTURE_ASSET_CLASS
from src.cli.create_asset_category_entry import main as create_asset_category_entry_main
from src.cli.main import build_parser, main
from src.cli.register_asset_entry import main as register_asset_entry_main
from src.cli.register_top_market_cap_assets_entry import (
    main as register_top_market_cap_assets_entry_main,
)
from src.cli.run_bars_datanode_entry import main as run_bars_datanode_entry_main
from src.registration.single_asset import OPTION_ASSET_CLASS
from src.registration.top_market_cap import SPOT_ASSET_CLASS, USDM_FUTURE_ASSET_CLASS


class CliMainTests(unittest.TestCase):
    def test_universe_commands_match_adr_0012(self) -> None:
        parser = build_parser()

        source = parser.parse_args(
            ["universe-source", "create", "--name", "Top 25", "--top-n", "25"]
        )
        self.assertEqual(source.provider, "coinlore")
        self.assertEqual(source.denomination, "USD")
        self.assertTrue(source.exclude_stablecoins)
        self.assertEqual(source.excluded_currency_symbols, [])

        source_with_exclusions = parser.parse_args(
            [
                "universe-source",
                "create",
                "--name",
                "Top 10",
                "--top-n",
                "10",
                "--exclude-currency-symbol",
                "DOGE",
                "--exclude-currency-symbol",
                "XRP",
            ]
        )
        self.assertEqual(source_with_exclusions.excluded_currency_symbols, ["DOGE", "XRP"])

        dry_run = parser.parse_args(["universe", "run", str(uuid.uuid4())])
        self.assertFalse(dry_run.execute)
        execution = parser.parse_args(["universe", "run", str(uuid.uuid4()), "--execute"])
        self.assertTrue(execution.execute)
        locked = parser.parse_args(["universe", "lock", str(uuid.uuid4())])
        self.assertEqual(locked.universe_command, "lock")
        unlocked = parser.parse_args(["universe", "unlock", str(uuid.uuid4())])
        self.assertEqual(unlocked.universe_command, "unlock")

        datanode = parser.parse_args(
            ["run-market-cap-datanode", "--universe-uid", str(uuid.uuid4())]
        )
        self.assertTrue(datanode.universe_uid)

    def test_register_top_market_cap_assets_defaults(self) -> None:
        parser = build_parser()

        args = parser.parse_args(["register-top-market-cap-assets"])

        self.assertEqual(args.command, "register-top-market-cap-assets")
        self.assertEqual(args.asset_class, SPOT_ASSET_CLASS)
        self.assertEqual(args.top_n, 100)
        self.assertEqual(args.quote_asset, "USDT")
        self.assertTrue(args.exclude_stablecoins)
        self.assertFalse(args.attach_pricing_details)
        self.assertFalse(args.force_refresh_top_n_market_cap_state)

    def test_main_dispatches_top_market_cap_registration_request(self) -> None:
        with patch("src.cli.main.run_top_market_cap_registration") as run_mock:
            exit_code = main(
                [
                    "register-top-market-cap-assets",
                    "--asset-class",
                    USDM_FUTURE_ASSET_CLASS,
                    "--top-n",
                    "100",
                    "--quote-asset",
                    "USDC",
                    "--include-stablecoins",
                    "--attach-pricing-details",
                    "--force-refresh-top-n-market-cap-state",
                ]
            )

        self.assertEqual(exit_code, 0)
        run_mock.assert_called_once()
        request = run_mock.call_args.kwargs["request"]
        self.assertEqual(request.asset_class, USDM_FUTURE_ASSET_CLASS)
        self.assertEqual(request.top_n, 100)
        self.assertEqual(request.quote_asset, "USDC")
        self.assertFalse(request.exclude_stablecoins)
        self.assertTrue(request.attach_pricing_details)
        self.assertTrue(request.force_refresh_top_n_market_cap_state)

    def test_register_asset_requires_symbol_and_dispatches_request(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            [
                "register-asset",
                "--asset-class",
                OPTION_ASSET_CLASS,
                "--symbol",
                "BTC-260327-100000-C",
            ]
        )
        self.assertEqual(args.command, "register-asset")
        self.assertEqual(args.asset_class, OPTION_ASSET_CLASS)
        self.assertEqual(args.symbol, "BTC-260327-100000-C")
        self.assertFalse(args.attach_pricing_details)

        with patch("src.cli.main.run_single_asset_registration") as run_mock:
            exit_code = main(
                [
                    "register-asset",
                    "--asset-class",
                    OPTION_ASSET_CLASS,
                    "--symbol",
                    "BTC-260327-100000-C",
                    "--attach-pricing-details",
                ]
            )

        self.assertEqual(exit_code, 0)
        run_mock.assert_called_once()
        request = run_mock.call_args.kwargs["request"]
        self.assertEqual(request.asset_class, OPTION_ASSET_CLASS)
        self.assertEqual(request.symbol, "BTC-260327-100000-C")
        self.assertTrue(request.attach_pricing_details)

    def test_run_bars_datanode_defaults_and_dispatches_request(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            [
                "run-bars-datanode",
                "ohlc",
                "--frequency-id",
                "1d",
                "--asset-category",
                "BINANCE__SPOT_PAIRS__USDT",
            ]
        )

        self.assertEqual(args.command, "run-bars-datanode")
        self.assertEqual(args.bars_command, "ohlc")
        self.assertEqual(args.frequency_id, "1d")
        self.assertEqual(args.asset_category_unique_identifier, "BINANCE__SPOT_PAIRS__USDT")
        with patch("src.cli.main.run_ohlc_bars_datanode") as run_mock:
            exit_code = main(
                [
                    "run-bars-datanode",
                    "ohlc",
                    "--frequency-id",
                    "4h",
                    "--ticker",
                    "BTC/USDT",
                    "--ticker",
                    "ETH/USDT",
                    "--asset-class",
                    "spot",
                ]
            )

        self.assertEqual(exit_code, 0)
        run_mock.assert_called_once()
        request = run_mock.call_args.kwargs["request"]
        self.assertEqual(request.frequency_id, "4h")
        self.assertEqual(request.tickers, ("BTC/USDT", "ETH/USDT"))
        self.assertEqual(request.asset_class, "spot")
        self.assertIsNone(request.asset_category_unique_identifier)
        self.assertFalse(hasattr(request, "force_update"))

    def test_create_asset_category_market_cap_dispatches_request(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            [
                "create-asset-category",
                "market-cap",
                "--asset-class",
                CATEGORY_USDM_FUTURE_ASSET_CLASS,
                "--top-n",
                "10",
                "--quote-asset",
                "USDT",
            ]
        )

        self.assertEqual(args.command, "create-asset-category")
        self.assertEqual(args.asset_category_command, "market-cap")
        self.assertEqual(args.asset_class, CATEGORY_USDM_FUTURE_ASSET_CLASS)
        self.assertEqual(args.top_n, 10)
        self.assertEqual(args.quote_asset, "USDT")
        self.assertTrue(args.exclude_stablecoins)
        self.assertFalse(args.force_refresh_top_n_market_cap_state)

        with patch("src.cli.main.create_top_market_cap_asset_category") as run_mock:
            exit_code = main(
                [
                    "create-asset-category",
                    "market-cap",
                    "--asset-class",
                    CATEGORY_USDM_FUTURE_ASSET_CLASS,
                    "--top-n",
                    "25",
                    "--quote-asset",
                    "USDC",
                    "--include-stablecoins",
                    "--force-refresh-top-n-market-cap-state",
                ]
            )

        self.assertEqual(exit_code, 0)
        run_mock.assert_called_once()
        request = run_mock.call_args.kwargs["request"]
        self.assertEqual(request.asset_class, CATEGORY_USDM_FUTURE_ASSET_CLASS)
        self.assertEqual(request.top_n, 25)
        self.assertEqual(request.quote_asset, "USDC")
        self.assertFalse(request.exclude_stablecoins)
        self.assertTrue(request.force_refresh_top_n_market_cap_state)

    def test_portfolio_market_cap_dispatches_quote_asset_to_builder(self) -> None:
        with patch("src.portfolios.builder.build_market_cap_portfolio") as build_mock:
            build_mock.return_value = type(
                "Result",
                (),
                {
                    "portfolio_unique_identifier": "BINANCE__TOP_20_MCAP__PORTFOLIO",
                    "portfolio_uid": "portfolio-uid",
                    "asset_count": 20,
                    "frequency_id": "1d",
                },
            )()
            exit_code = main(
                [
                    "portfolio",
                    "market-cap",
                    "--asset-category",
                    "BINANCE__TOP_20_MCAP",
                    "--top-n",
                    "20",
                    "--quote-asset",
                    "USDT",
                ]
            )

        self.assertEqual(exit_code, 0)
        build_mock.assert_called_once()
        self.assertEqual(build_mock.call_args.args[0], "BINANCE__TOP_20_MCAP")
        self.assertEqual(build_mock.call_args.kwargs["quote_asset"], "USDT")

    def test_portfolio_prepare_interpolated_prices_uses_shared_service(self) -> None:
        result = type(
            "Result",
            (),
            {
                "interpolated_table_name": "dynamic_prices",
                "interpolated_table_uid": "dynamic-uid",
                "source_table_name": "source_prices",
                "source_table_uid": "source-uid",
                "source_cadence": "1d",
            },
        )()
        with patch(
            "src.portfolios.interpolated_prices_setup.prepare_interpolated_prices_schema",
            return_value=result,
        ) as prepare:
            exit_code = main(
                [
                    "portfolio",
                    "prepare-interpolated-prices",
                    "--frequency-id",
                    "1d",
                    "--revision-message",
                    "dynamic prices",
                    "--check-only",
                ]
            )

        self.assertEqual(exit_code, 0)
        prepare.assert_called_once_with(
            frequency_id="1d",
            revision_message="dynamic prices",
            check_only=True,
            emit=print,
        )

    def test_portfolio_move_series_rollback_dispatches_to_move_series(self) -> None:
        from src.portfolios.series_cutover import SeriesCutoverReport

        configuration_uid = str(uuid.uuid4())
        with (
            patch(
                "src.portfolios.series_cutover.move_series",
                return_value=SeriesCutoverReport(dry_run=False, rollback=True),
            ) as move_series,
            redirect_stdout(io.StringIO()),
        ):
            exit_code = main(
                [
                    "portfolio",
                    "move-series",
                    "--rollback",
                    "--execute",
                    "--portfolio-configuration-uid",
                    configuration_uid,
                ]
            )

        self.assertEqual(exit_code, 0)
        move_series.assert_called_once_with(
            signal_configuration_uids=None,
            portfolio_configuration_uids=[configuration_uid],
            dry_run=False,
            rollback=True,
            emit=print,
        )
        self.assertFalse(build_parser().parse_args(["portfolio", "move-series"]).rollback)

    def test_migrations_revision_local_selects_the_local_api_before_autogenerating(
        self,
    ) -> None:
        order: list[object] = []
        with (
            patch(
                "metatables.configure_local_client",
                side_effect=lambda: order.append("local"),
            ),
            patch(
                "metatables.cli.migrations.revision",
                side_effect=lambda **kwargs: order.append(("revision", kwargs["provider"])),
            ),
            patch("src.migrations.scopes.build_scoped_provider", return_value=object()),
            patch("src.migrations.scopes.active_scoped_provider", None),
            patch("builtins.print"),
        ):
            exit_code = main(
                ["migrations", "revision", "--scope", "assets", "--name", "assets", "--local"]
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            order, ["local", ("revision", "src.migrations.scopes:active_scoped_provider")]
        )

    def test_migrations_revision_without_local_keeps_the_selected_environment(self) -> None:
        with (
            patch("metatables.configure_local_client") as configure,
            patch("metatables.cli.migrations.revision") as revision,
            patch("src.migrations.scopes.build_scoped_provider", return_value=object()),
            patch("src.migrations.scopes.active_scoped_provider", None),
            patch("builtins.print"),
        ):
            exit_code = main(["migrations", "revision", "--scope", "assets", "--name", "assets"])

        self.assertEqual(exit_code, 0)
        configure.assert_not_called()
        revision.assert_called_once()

    def test_register_asset_entry_prepends_subcommand(self) -> None:
        with patch("src.cli.register_asset_entry.cli_main") as cli_main_mock:
            exit_code = register_asset_entry_main(["--asset-class", "spot", "--symbol", "BTC/USDT"])

        self.assertEqual(exit_code, cli_main_mock.return_value)
        cli_main_mock.assert_called_once_with(
            ["register-asset", "--asset-class", "spot", "--symbol", "BTC/USDT"]
        )

    def test_register_top_market_cap_assets_entry_prepends_subcommand(self) -> None:
        with patch("src.cli.register_top_market_cap_assets_entry.cli_main") as cli_main_mock:
            exit_code = register_top_market_cap_assets_entry_main(
                ["--asset-class", "spot", "--top-n", "100"]
            )

        self.assertEqual(exit_code, cli_main_mock.return_value)
        cli_main_mock.assert_called_once_with(
            ["register-top-market-cap-assets", "--asset-class", "spot", "--top-n", "100"]
        )

    def test_create_asset_category_entry_prepends_subcommand(self) -> None:
        with patch("src.cli.create_asset_category_entry.cli_main") as cli_main_mock:
            exit_code = create_asset_category_entry_main(
                ["market-cap", "--asset-class", "usdm-future", "--top-n", "10"]
            )

        self.assertEqual(exit_code, cli_main_mock.return_value)
        cli_main_mock.assert_called_once_with(
            [
                "create-asset-category",
                "market-cap",
                "--asset-class",
                "usdm-future",
                "--top-n",
                "10",
            ]
        )

    def test_register_asset_entry_uses_process_argv_when_none(self) -> None:
        with patch("src.cli.register_asset_entry.sys.argv", ["register-asset", "--help"]):
            with patch("src.cli.register_asset_entry.cli_main") as cli_main_mock:
                exit_code = register_asset_entry_main()

        self.assertEqual(exit_code, cli_main_mock.return_value)
        cli_main_mock.assert_called_once_with(["register-asset", "--help"])

    def test_register_top_market_cap_assets_entry_uses_process_argv_when_none(self) -> None:
        with patch(
            "src.cli.register_top_market_cap_assets_entry.sys.argv",
            ["register-top-market-cap-assets", "--help"],
        ):
            with patch("src.cli.register_top_market_cap_assets_entry.cli_main") as cli_main_mock:
                exit_code = register_top_market_cap_assets_entry_main()

        self.assertEqual(exit_code, cli_main_mock.return_value)
        cli_main_mock.assert_called_once_with(["register-top-market-cap-assets", "--help"])

    def test_create_asset_category_entry_uses_process_argv_when_none(self) -> None:
        with patch(
            "src.cli.create_asset_category_entry.sys.argv",
            ["create-asset-category", "--help"],
        ):
            with patch("src.cli.create_asset_category_entry.cli_main") as cli_main_mock:
                exit_code = create_asset_category_entry_main()

        self.assertEqual(exit_code, cli_main_mock.return_value)
        cli_main_mock.assert_called_once_with(["create-asset-category", "--help"])

    def test_run_bars_datanode_entry_prepends_subcommand(self) -> None:
        with patch("src.cli.run_bars_datanode_entry.cli_main") as cli_main_mock:
            exit_code = run_bars_datanode_entry_main(
                ["ohlc", "--frequency-id", "1d", "--asset-category", "BINANCE__SPOT_PAIRS__USDT"]
            )

        self.assertEqual(exit_code, cli_main_mock.return_value)
        cli_main_mock.assert_called_once_with(
            [
                "run-bars-datanode",
                "ohlc",
                "--frequency-id",
                "1d",
                "--asset-category",
                "BINANCE__SPOT_PAIRS__USDT",
            ]
        )

    def test_run_bars_datanode_entry_uses_process_argv_when_none(self) -> None:
        with patch("src.cli.run_bars_datanode_entry.sys.argv", ["run-bars-datanode", "--help"]):
            with patch("src.cli.run_bars_datanode_entry.cli_main") as cli_main_mock:
                exit_code = run_bars_datanode_entry_main()

        self.assertEqual(exit_code, cli_main_mock.return_value)
        cli_main_mock.assert_called_once_with(["run-bars-datanode", "--help"])

    def test_main_returns_clean_symbol_error_instead_of_traceback(self) -> None:
        stderr = io.StringIO()

        with patch(
            "src.cli.main.run_single_asset_registration",
            side_effect=ValueError("Binance SPOT symbol 'BTCulo' was not found in exchangeInfo."),
        ):
            with redirect_stderr(stderr):
                exit_code = main(["register-asset", "--asset-class", "spot", "--symbol", "BTCulo"])

        self.assertEqual(exit_code, 2)
        self.assertIn(
            "error: Binance SPOT symbol 'BTCulo' was not found in exchangeInfo.",
            stderr.getvalue(),
        )
        self.assertNotIn("Traceback", stderr.getvalue())

    def test_main_returns_clean_runtime_error(self) -> None:
        stderr = io.StringIO()

        with patch(
            "src.cli.main.run_single_asset_registration",
            side_effect=RuntimeError("Conflicting existing assets were found."),
        ):
            with redirect_stderr(stderr):
                exit_code = main(
                    ["register-asset", "--asset-class", "spot", "--symbol", "BTC/USDT"]
                )

        self.assertEqual(exit_code, 1)
        self.assertIn("error: Conflicting existing assets were found.", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
