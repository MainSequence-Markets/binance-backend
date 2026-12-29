"""Register a Binance Demo account in the current signed-in connector branch."""

import argparse
import getpass
import sys
import warnings
from uuid import UUID


def demo_release(family):
    from mainsequence.client import ResourceRelease
    from mainsequence.code_repository_context import resolve_code_repository_branch_uid

    branch = resolve_code_repository_branch_uid("Register Binance Demo account")
    name = {"spot": "app", "usdm": "usdm"}[family]
    matches = [
        item
        for item in ResourceRelease.filter(release_kind="fastapi")
        if str(item.code_repository_branch_uid) == str(branch)
        and item.name == name
        and item.active_revision
    ]
    if len(matches) != 1:
        raise RuntimeError("The target release is unavailable.")
    return ResourceRelease.by_uid(str(matches[0].uid))


def register(family, release):
    configuration = release.request(
        "GET", "/v1/project-state/configuration", timeout=120, ready_timeout=120
    )
    configuration.raise_for_status()
    profile = configuration.json()
    if (
        profile.get("account_family") != family
        or profile.get("paper_environment") != "binance_demo"
    ):
        raise RuntimeError("Unexpected release profile.")
    print(
        f"Binance Demo Trading · {family} · {profile.get('organization_environment_name') or profile['organization_environment_uid']}"
    )
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        key = getpass.getpass("Demo API key (hidden): ").strip()
        secret = getpass.getpass("Demo secret key (hidden): ").strip()
    if not key or not secret:
        raise ValueError("Both keys are required.")
    response = release.request(
        "POST",
        "/v1/accounts",
        json={
            "environment": "paper",
            "credentials": {"source": "managed", "api_key": key, "secret_key": secret},
        },
        timeout=240,
        ready_timeout=120,
        idempotent=False,
        allow_redirects=False,
    )
    if response.status_code != 201:
        raise RuntimeError("Registration was not confirmed.")
    return UUID(str(response.json()["uid"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("family", choices=["spot", "usdm"])
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.error("Use an interactive terminal. Piped credentials are refused.")
    try:
        uid = register(args.family, demo_release(args.family))
    except (Exception, KeyboardInterrupt):
        print(
            "Demo registration was not confirmed. Check the release and Accounts before retrying.",
            file=sys.stderr,
        )
        return 1
    print(f"Registered Demo account {uid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
