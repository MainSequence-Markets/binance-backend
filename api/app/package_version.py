"""This connector's version, whether installed or run from its source checkout."""

from __future__ import annotations

import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

DISTRIBUTION_NAME = "binance-connectors"
SOURCE_CHECKOUT_ROOT = Path(__file__).resolve().parents[2]


def package_version() -> str:
    """Return the installed version, else the one the checkout's pyproject.toml declares.

    Main Sequence images run this repository from ``/workspace`` without installing it
    (platform ADR-080), so the deployed API has no package metadata for its own name.
    """
    try:
        return version(DISTRIBUTION_NAME)
    except PackageNotFoundError:
        pyproject = SOURCE_CHECKOUT_ROOT / "pyproject.toml"
        if not pyproject.is_file():
            raise RuntimeError("binance-connectors package metadata is unavailable.") from None
        project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
        declared = project.get("version")
        if project.get("name") != DISTRIBUTION_NAME or not isinstance(declared, str) or not declared.strip():
            raise RuntimeError("binance-connectors package version is unavailable.") from None
        return declared
