from __future__ import annotations

import sys
import tomllib
from importlib.metadata import packages_distributions, version
from pathlib import Path
from types import SimpleNamespace

from packaging.version import Version

from src.data_nodes.binance_bars import (
    BinanceBarsBaseConfig,
    BinanceTradeImbalanceBarsNode,
)
from src.data_nodes.binance_bars_storage import BinanceTradeImbalanceBarsStorage
from src.migrations.registry import metatable_provider_models
from src.portfolios.market_cap_series import BinanceMarketCap, BinanceMarketCapStorage


def test_runtime_dependency_versions_are_sdk9_targets() -> None:
    assert Version("9.0.32") <= Version(version("mainsequence")) < Version("10")
    assert Version("0.1.61") <= Version(version("mainsequence-metatable")) < Version("0.2")
    # Exactly the release the Environment's MainSequence Markets deployment runs: 3.0.0 brings the
    # Markets API client and the portfolio contract instances (ms-markets ADR 0047), 3.4.0 the
    # one-call account registration (ms-markets ADR 0051).
    assert Version(version("ms-markets")) == Version("3.4.0")


def test_fixed_identity_nodes_use_sdk8_output_table_hook() -> None:
    assert (
        BinanceTradeImbalanceBarsNode._required_output_table() is BinanceTradeImbalanceBarsStorage
    )
    assert BinanceMarketCap._required_output_table() is BinanceMarketCapStorage
    assert not hasattr(BinanceTradeImbalanceBarsNode, "_required_storage_table")
    assert not hasattr(BinanceMarketCap, "_required_storage_table")


def test_asset_scope_boundary_normalizes_legacy_asset_rows() -> None:
    config = BinanceBarsBaseConfig(
        asset_list=[
            "BTC/USDT__BINANCE",
            {"asset_identifier": "ETH/USDT__BINANCE"},
            SimpleNamespace(unique_identifier="SOL/USDT__BINANCE"),
        ]
    )

    assert config.asset_list == [
        "BTC/USDT__BINANCE",
        "ETH/USDT__BINANCE",
        "SOL/USDT__BINANCE",
    ]


def test_provider_models_have_sdk8_catalog_metadata() -> None:
    models = metatable_provider_models()
    # The ms-markets portfolio contract instances (ADR 0047) carry the contract's identifier.
    instance_identifiers = {
        model.__metatable_identifier__
        for model in models
        if not hasattr(model, "__markets_base_identifier__")
    }
    assert instance_identifiers == {
        "binance-connectors.PortfoliosTS.main",
        "binance-connectors.PortfolioWeightsTS.main",
        "binance-connectors.SignalWeightsTS.main",
        "binance-connectors.PortfolioRebalanceStateTS.main",
        "binance-connectors.PortfolioCalendarEventsTS.main",
        "binance-connectors.PortfolioEventLedgerTS.main",
    }

    assert {
        model.__markets_base_identifier__
        for model in models
        if hasattr(model, "__markets_base_identifier__")
    } == {
        "binance_1d_trade_bars",
        "BinanceAssetCharacteristics",
        "BinanceSpotAccountDetails",
        "BinanceFuturesAccountDetail",
        "BinanceMarketCapTS",
        "UniverseSource",
        "AssetUniverse",
        "DerivedUniverse",
        "DerivedUniverseMapping",
        "BinanceBarsConfiguration",
        "BinanceMarketCapSignalConfiguration",
        "PortfolioRebalanceConfiguration",
        "BinanceMarketCapPortfolioConfiguration",
        "BinancePerpetualFundingRateTS",
        "BinancePortfolioMarkTS",
    }
    for model in models:
        assert model.__metatable_description__.strip()
        for column in model.__table__.columns:
            assert column.info.get("label"), f"{model.__name__}.{column.name} has no label"
            assert column.info.get("description"), (
                f"{model.__name__}.{column.name} has no description"
            )


def test_derived_universe_revision_targets_registered_asset_category_table() -> None:
    from msm.models import AssetCategoryTable

    revision = Path(__file__).resolve().parents[1].joinpath(
        "src/migrations/versions/binance_connectors/0015_adr_0014_derived_universe_bridge.py"
    )
    source = revision.read_text()

    assert f'["{AssetCategoryTable.__table__.fullname}.uid"]' in source
    assert '["ms_markets__asset_category.uid"]' not in source


def test_derived_cardinality_revision_only_removes_target_size() -> None:
    revision = Path(__file__).resolve().parents[1].joinpath(
        "src/migrations/versions/binance_connectors/0016_derive_derived_universe_cardinality.py"
    )
    source = revision.read_text()

    assert "down_revision: Union[str, Sequence[str], None] = '0015'" in source
    assert 'op.drop_column("binance_connectors__derived_universe", "target_size")' in source
    assert "binance_connectors__market_cap_portfolio_configuration" not in source
    assert "binance_connectors__universe_source" not in source


def test_production_code_does_not_use_removed_updater_run_keywords() -> None:
    project_root = Path(__file__).resolve().parents[1]
    production_files = [
        *project_root.joinpath("src").rglob("*.py"),
        *project_root.joinpath("examples").rglob("*.py"),
    ]
    source = "\n".join(path.read_text() for path in production_files)

    assert "debug_mode=" not in source
    assert "force_update=" not in source


def test_no_top_level_src_name_shadows_another_module() -> None:
    # Hosted runtimes run with PYTHONPATH=/workspace/src:/workspace, so a top-level name under
    # src/ wins over the standard library and every installed package. src/metatables.py
    # shadowed the MetaTables client that way (IBKR's first hosted migration failed on import).
    def normalize(name: str) -> str:
        return name.lower().replace("_", "-")

    root = Path(__file__).resolve().parents[1]
    own = normalize(tomllib.loads((root / "pyproject.toml").read_text())["project"]["name"])
    taken = set(sys.stdlib_module_names) | {
        name
        for name, distributions in packages_distributions().items()
        if own not in {normalize(distribution) for distribution in distributions}
    }
    names = {path.stem for path in (root / "src").iterdir() if not path.name.startswith(("_", "."))}
    assert not names & taken
