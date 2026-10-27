"""The deployed API must know its version without an installed distribution (platform ADR-080)."""

from __future__ import annotations

import re
import tomllib
from importlib.metadata import PackageNotFoundError
from pathlib import Path

import pytest
from api.app import package_version as module

ROOT = Path(__file__).resolve().parents[1]
DECLARED = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def _not_installed(name: str) -> str:
    raise PackageNotFoundError(name)


def test_installed_metadata_is_preferred(monkeypatch):
    monkeypatch.setattr(module, "version", lambda name: "9.9.9")

    assert module.package_version() == "9.9.9"


def test_checkout_declares_the_version_when_not_installed(monkeypatch):
    monkeypatch.setattr(module, "version", _not_installed)

    assert module.package_version() == DECLARED


def test_missing_checkout_and_metadata_fail_clearly(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "version", _not_installed)
    monkeypatch.setattr(module, "SOURCE_CHECKOUT_ROOT", tmp_path)

    with pytest.raises(RuntimeError, match="metadata is unavailable"):
        module.package_version()


def test_only_the_helper_reads_this_distributions_metadata():
    lookup = re.compile(r"""(version|distribution|metadata)\(\s*["']binance[-_]connectors["']""")
    offenders = [
        str(path.relative_to(ROOT))
        for root in ("api", "src", "jobs", "scripts")
        if (ROOT / root).is_dir()
        for path in (ROOT / root).rglob("*.py")
        if lookup.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []
