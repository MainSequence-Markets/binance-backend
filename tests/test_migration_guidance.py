"""Nobody migrates a hosted runtime by hand: guidance names the local runtime or the deployment Job."""

from __future__ import annotations

import json
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
# An invocation with arguments; `metatables --local migrations upgrade ...` does not match.
HOSTED_INVOCATION = re.compile(r"metatables\s+migrations\s+(?:upgrade|downgrade)\s+\S")


def _guidance_files() -> list[Path]:
    paths = [
        PROJECT_ROOT / "README.md",
        PROJECT_ROOT / "AGENTS.md",
        PROJECT_ROOT / ".agents" / "skills" / "mainsequence-project" / "SKILL.md",
    ]
    for directory in ("src", "api", "examples", "scripts", "agents"):
        paths.extend(sorted((PROJECT_ROOT / directory).rglob("*.py")))
    # ADRs record past decisions verbatim; ADR 0016 records this rule.
    paths.extend(
        path for path in sorted((PROJECT_ROOT / "docs").rglob("*.md")) if "adr" not in path.parts
    )
    return paths


def test_guidance_never_runs_upgrade_or_downgrade_against_a_hosted_runtime() -> None:
    offenders = [
        f"{path.relative_to(PROJECT_ROOT)}: {match.group(0)}"
        for path in _guidance_files()
        for match in HOSTED_INVOCATION.finditer(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []


def test_vscode_metatables_migration_commands_select_the_local_runtime() -> None:
    launch = json.loads((PROJECT_ROOT / ".vscode" / "launch.json").read_text(encoding="utf-8"))
    commands = [
        configuration["args"]
        for configuration in launch["configurations"]
        if configuration.get("module") == "metatables.cli.app"
        and "migrations" in configuration.get("args", [])
    ]

    assert commands
    assert all(args[0] == "--local" for args in commands)


def test_dynamic_storage_preparation_runs_metatables_with_local() -> None:
    source = (PROJECT_ROOT / "src" / "portfolios" / "interpolated_prices_setup.py").read_text(
        encoding="utf-8"
    )

    assert re.findall(r'"--local",\s*"migrations",\s*"(\w+)"', source) == ["revision", "upgrade"]
