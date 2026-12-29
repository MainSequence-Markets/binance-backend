"""Compare packaged APIs, CLI flags and Agent catalogs in two independently installed checkouts."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

SNAPSHOT = """
import json
from {package}.api.app.main import app
from {package}.agent_tools import PROJECT_AGENT_TOOL_NAMES
import argparse
from {package}.cli.main import build_parser
def catalog(parser, path=""):
    result={{path: sorted(flag for a in parser._actions for flag in a.option_strings)}}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                result.update(catalog(child, (path+" "+name).strip()))
    return result
print(json.dumps([app.openapi(),PROJECT_AGENT_TOOL_NAMES,catalog(build_parser())]))
"""


def snapshot(directory, package):
    process = subprocess.run(
        [str(directory / ".venv/bin/python"), "-B", "-c", SNAPSHOT.format(package=package)],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(process.stdout.splitlines()[-1])


def operations(spec):
    def expand(node, parents=()):
        if isinstance(node, list):
            return [expand(item, parents) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            key = node["$ref"].split("/")[-1]
            if key in parents:
                return "$recursive"
            return expand(spec["components"]["schemas"][key], (*parents, key))
        return {
            key: expand(value, parents)
            for key, value in node.items()
            if key not in {"description", "title", "example", "examples", "$comment"}
            or isinstance(value, dict)
        }

    return {
        f"{verb.upper()} {path}": expand(
            dict(
                parameters={f"{p['in']} {p['name']}": p for p in route.get("parameters", [])},
                request=route.get("requestBody"),
                response=route["responses"],
            )
        )
        for path, routes in spec["paths"].items()
        for verb, route in routes.items()
    }


def venue_adjustments(reference, family):
    """Apply the precise exceptions enumerated in ADR 0025 to the reference schema."""
    data = json.loads(json.dumps(reference))
    schemas = data["components"]["schemas"]
    for schema, name in (
        ("AssetRegistrationDiscoveryResponse", "missing_symbols_from_alpaca"),
        ("AssetRegistrationExecuteResponse", "not_registered_missing_alpaca_symbols"),
        ("RegisteredAssetResponse", "alpaca_asset_id"),
    ):
        model = schemas[schema]
        replacement = name.replace("alpaca", "binance")
        fields = model["properties"]
        fields[replacement] = fields.pop(name)
        required = model.get("required", [])
        if name in required:
            required[required.index(name)] = replacement
    managed = {"$ref": "#/components/schemas/ManagedAlpacaCredentials"}
    schemas["AccountRegistrationRequest"]["properties"]["credentials"] = managed
    schemas["AccountUpdateRequest"]["properties"]["credentials"]["anyOf"][0] = managed
    for name in ("PortfolioBarsProfileRequest", "InlinePortfolioBarsConfigurationRequest"):
        fields = schemas[name]["properties"]
        fields["feed"]["default"] = family
        fields["adjustment"]["default"] = "raw"
    schemas["PortfolioRebalanceConfigurationCreateRequest"]["properties"]["calendar_identifier"][
        "default"
    ] = "CRYPTO_24_7"
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("alpaca", type=Path, help="Local Alpaca checkout with its own .venv")
    args = parser.parse_args()
    reference, tools, reference_cli = snapshot(args.alpaca.resolve(), "alpaca_connectors")
    current, actual, cli = snapshot(Path(__file__).resolve().parents[1], "binance_connectors")
    target = operations(reference)
    observed = operations(current)
    family = current["components"]["schemas"]["PortfolioBarsProfileRequest"]["properties"]["feed"][
        "default"
    ]
    if family not in {"spot", "usdm"}:
        raise SystemExit("Unrecognized market family.")
    # Providers release independently. Each backend tests its own version against its package.
    field = "ProjectConfigurationResponse"
    adjusted = venue_adjustments(reference, family)
    adjusted["components"]["schemas"][field]["properties"]["api_version"]["default"] = current[
        "info"
    ]["version"]
    expected = operations(adjusted)
    unexpected = []
    print(f"{len(current['paths'])} paths, {len(observed)} operations, {len(actual)} Agent tools")
    for route in sorted(target.keys() | observed.keys()):
        if target.get(route) != observed.get(route):
            print("  " + route)
        if expected.get(route) != observed.get(route):
            unexpected.append(route)
    if {t.replace("alpaca_", "binance_", 1) for t in tools} != set(actual):
        unexpected.append("Agent catalog")
    for path in ("account backfill-listing-fields", "portfolio adopt"):
        del reference_cli[path]
    for path in ("account register", "account update"):
        for flag in ("--api-key-secret-name", "--secret-key-secret-name"):
            reference_cli[path].remove(flag)
    for path in sorted(cli.keys() | reference_cli.keys()):
        if reference_cli.get(path) != cli.get(path):
            unexpected.append(f"CLI {path}")
    if unexpected:
        raise SystemExit("Unexpected differences in " + ", ".join(unexpected))
    print(
        "Only documented differences in HTTP schemas, CLI commands and flags, and Agent tool names."
    )


if __name__ == "__main__":
    main()
