"""Prepare the dynamic ``InterpolatedPrices`` storage used by Binance portfolios.

The storage is this connector's own table in the ``binance-connectors`` namespace
(``binance_connectors__interpolated_prices__<suffix>``, ms-markets ADR 0047). Its name derives from
the source bars ``TimeIndexMetaTable`` UID and cadence, so each environment has its own table. Two
paths create and register it:

- Local development: :func:`prepare_interpolated_prices_schema` selects the laptop's running
  local MetaTables API (``metatables serve --local``, started from any checkout), generates the
  revision when none creates the table, and applies it with ``metatables --local migrations``.
- Hosted environments: the deployment workflow's migration Job
  (``src/jobs/migrate_binance_connectors.py``) applies the dynamic provider configured by
  :func:`plan_deployment_interpolated_prices_migration`, once a committed revision creates the
  environment's table. Nobody migrates a hosted runtime by hand.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import DEFAULT_PORTFOLIO_FREQUENCY_ID

EmitFn = Callable[[str], None]
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class InterpolatedPricesPreparationResult:
    """Registered source and dynamic-storage identities produced by setup."""

    source_table_name: str
    source_table_uid: str
    source_cadence: str
    source_cadence_repaired: bool
    interpolated_table_name: str
    interpolated_table_uid: str
    revision_created: bool


@dataclass(frozen=True)
class DeploymentInterpolatedPricesPlan:
    """How the deployment migration Job applies the dynamic ``InterpolatedPrices`` provider.

    ``provider_env`` holds the provider's environment variables when the source resolved, also when
    the provider is skipped, so a developer can author the missing revision for this environment.
    """

    provider_env: dict[str, str]
    table_name: str | None
    skip_reason: str | None = None


def _model_table_name(model: type[Any]) -> str:
    table = getattr(model, "__table__", None)
    table_name = getattr(table, "name", None)
    if table_name in (None, ""):
        raise RuntimeError(f"Cannot resolve SQL table name for {model!r}.")
    return str(table_name)


def _project_versions_dir() -> Path:
    from metatables.migrations import namespace_version_slug

    from ..migrations import PROJECT_METATABLE_NAMESPACE

    return (
        _PROJECT_ROOT
        / "src"
        / "migrations"
        / "versions"
        / namespace_version_slug(PROJECT_METATABLE_NAMESPACE)
    )


def _revision_contains_table(table_name: str) -> bool:
    versions_dir = _project_versions_dir()
    if not versions_dir.exists():
        return False

    for path in sorted(versions_dir.glob("*.py")):
        if path.name == "__init__.py":
            continue
        try:
            if table_name in path.read_text(encoding="utf-8"):
                return True
        except (OSError, UnicodeDecodeError):
            continue
    return False


def _command_env(overrides: dict[str, str]) -> dict[str, str]:
    env = os.environ.copy()
    # Only the project root: provider references are ``src.``-qualified, and putting ``src/`` itself
    # on the path would let ``src/metatables.py`` shadow the installed ``metatables`` package.
    paths = [str(_PROJECT_ROOT)]
    existing_pythonpath = env.get("PYTHONPATH")
    if existing_pythonpath:
        paths.append(existing_pythonpath)
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env.update(overrides)
    return env


def _run_metatables_command(
    args: list[str],
    *,
    env: dict[str, str],
    emit: EmitFn | None,
) -> subprocess.CompletedProcess[str]:
    # ``metatables.cli.app`` is the module behind the ``metatables`` console script.
    command = [sys.executable, "-m", "metatables.cli.app", *args]
    if emit is not None:
        emit(f"Running: {' '.join(command)}")
    result = subprocess.run(
        command,
        cwd=_PROJECT_ROOT,
        env=_command_env(env),
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if result.stdout and emit is not None:
        emit(result.stdout.rstrip())
    if result.returncode != 0:
        output = result.stdout or "<no output captured>"
        if len(output) > 12_000:
            output = "... output truncated to last 12000 characters ...\n" + output[-12_000:]
        raise RuntimeError(
            "Dynamic InterpolatedPrices migration command failed.\n"
            f"Exit code: {result.returncode}\n"
            f"Command: {' '.join(command)}\n"
            f"Captured output:\n{output}"
        )
    return result


def _select_local_runtime(emit: EmitFn | None) -> str:
    """Point this process at the laptop's running local MetaTables API, in Local mode.

    Since MetaTables 0.1.19 a laptop runs one local API, whichever checkout started it, and
    ``configure_local_client()`` takes no project: it reads that API's ``server.json`` from the local
    storage directory (``METATABLES_LOCAL_STORAGE_DIR`` when set).
    """

    from metatables import configure_local_client, get_runtime_status

    url = configure_local_client()
    if get_runtime_status().get("local_mode") is not True:
        raise RuntimeError(
            f"The MetaTables API at {url} is not running in Local mode. Restart "
            "`metatables serve --local` before preparing storage. Hosted environments are "
            "migrated by the deployment workflow's migration Job."
        )
    if emit is not None:
        emit(f"Local MetaTables runtime: {url}")
    return url


def _revision_message(
    *,
    requested_message: str | None,
    storage_table_name: str,
) -> str:
    if requested_message:
        return requested_message
    table_suffix = storage_table_name.rsplit("_", 1)[-1]
    return f"binance portfolio interpolated prices {table_suffix}"


def prepare_interpolated_prices_schema(
    *,
    frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    revision_message: str | None = None,
    check_only: bool = False,
    emit: EmitFn | None = None,
) -> InterpolatedPricesPreparationResult:
    """Attach the bars source, optionally migrate dynamic storage, and verify registration.

    Preparation writes only to the local MetaTables runtime: before any catalog call it selects
    the laptop's running local API (``metatables serve --local``) and requires Local mode, then
    generates the revision when none creates the table and applies it with
    ``metatables --local migrations``. Hosted environments are migrated by the deployment
    workflow's migration Job. ``check_only`` verifies registration in the environment this process
    selects, without writes or migrations.
    """

    if not check_only:
        _select_local_runtime(emit)

    from metatables import TimeIndexMetaTable

    from ..assets.msm_runtime import attach_bars_runtime
    from ..data_nodes.binance_bars_storage import trade_time_bars_storage
    from .builder import normalize_market_cap_portfolio_frequency
    from .interpolated_prices_schema import (
        DYNAMIC_MIGRATION_PROVIDER,
        configured_binance_interpolated_prices_storage,
        dynamic_provider_env,
        find_interpolated_prices_storage_for_source,
        repair_source_cadence_metadata,
        source_cadence_from_meta_table,
        source_time_index_meta_table_uid,
    )
    from .prices import resolve_bars_table_uid

    frequency_id = normalize_market_cap_portfolio_frequency(frequency_id)
    source_storage = trade_time_bars_storage(frequency_id)
    attach_bars_runtime([source_storage])
    source_table_name = _model_table_name(source_storage)
    source_uid = resolve_bars_table_uid(frequency_id)
    try:
        source_meta_table = TimeIndexMetaTable.get_by_uid(source_uid)
    except Exception as exc:
        raise RuntimeError(
            "Trade-time bars MetaTable UID was resolved from the attached runtime, but "
            f"the backend row could not be loaded by uid={source_uid!r}."
        ) from exc

    expected_cadence = str(getattr(source_storage, "__cadence__", frequency_id))
    if check_only:
        source_cadence = source_cadence_from_meta_table(source_meta_table)
        source_cadence_repaired = False
    else:
        source_meta_table, source_cadence, source_cadence_repaired = repair_source_cadence_metadata(
            source_meta_table,
            expected_cadence=expected_cadence,
        )
    source_uid = source_time_index_meta_table_uid(source_meta_table)
    storage_table = configured_binance_interpolated_prices_storage(
        source_time_index_meta_table_uid=source_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=frequency_id,
    )
    storage_table_name = _model_table_name(storage_table)
    provider_env = dynamic_provider_env(
        source_time_index_meta_table_uid=source_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=frequency_id,
    )

    _, existing = find_interpolated_prices_storage_for_source(
        source_time_index_meta_table_uid=source_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=frequency_id,
    )
    if check_only:
        if existing is None:
            raise RuntimeError(
                "Configured InterpolatedPrices storage is not registered: "
                f"{storage_table_name}. In local development, run the command again without "
                "--check-only; hosted environments are migrated by the deployment workflow's "
                "migration Job once a committed revision creates the table."
            )
        return InterpolatedPricesPreparationResult(
            source_table_name=source_table_name,
            source_table_uid=source_uid,
            source_cadence=source_cadence,
            source_cadence_repaired=False,
            interpolated_table_name=storage_table_name,
            interpolated_table_uid=str(existing.uid),
            revision_created=False,
        )
    revision_created = False
    if existing is None and not _revision_contains_table(storage_table_name):
        _run_metatables_command(
            [
                "--local",
                "migrations",
                "revision",
                "--provider",
                DYNAMIC_MIGRATION_PROVIDER,
                "--autogenerate",
                "-m",
                _revision_message(
                    requested_message=revision_message,
                    storage_table_name=storage_table_name,
                ),
            ],
            env=provider_env,
            emit=emit,
        )
        revision_created = True

    _run_metatables_command(
        [
            "--local",
            "migrations",
            "upgrade",
            "--provider",
            DYNAMIC_MIGRATION_PROVIDER,
            "head",
        ],
        env=provider_env,
        emit=emit,
    )
    _, registered = find_interpolated_prices_storage_for_source(
        source_time_index_meta_table_uid=source_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=frequency_id,
    )
    if registered is None:
        raise RuntimeError(
            "Dynamic InterpolatedPrices table is still not registered after upgrade: "
            f"{storage_table_name}"
        )

    return InterpolatedPricesPreparationResult(
        source_table_name=source_table_name,
        source_table_uid=source_uid,
        source_cadence=source_cadence,
        source_cadence_repaired=source_cadence_repaired,
        interpolated_table_name=storage_table_name,
        interpolated_table_uid=str(registered.uid),
        revision_created=revision_created,
    )


def plan_deployment_interpolated_prices_migration(
    frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
) -> DeploymentInterpolatedPricesPlan:
    """Configure the dynamic provider for the migration Job from the selected environment.

    Read-only. Run it after ``src.migrations:migration`` has registered the trade-time bars table.
    The dynamic table's name derives from that table's MetaTable UID and cadence in this
    environment, so the provider applies only when a committed revision creates the table; that
    revision's DDL is already applied by ``src.migrations:migration``, which shares the history.
    """

    from ..data_nodes.binance_bars_storage import trade_time_bars_storage
    from .interpolated_prices_schema import (
        configured_binance_interpolated_prices_storage,
        dynamic_provider_env,
        find_time_index_meta_table_by_physical_name,
        source_cadence_from_meta_table,
        source_time_index_meta_table_uid,
    )

    source_table_name = _model_table_name(trade_time_bars_storage(frequency_id))
    source_meta_table = find_time_index_meta_table_by_physical_name(source_table_name)
    if source_meta_table is None:
        return DeploymentInterpolatedPricesPlan(
            provider_env={},
            table_name=None,
            skip_reason=f"source bars table {source_table_name} is not registered",
        )
    try:
        source_cadence = source_cadence_from_meta_table(source_meta_table)
    except RuntimeError:
        return DeploymentInterpolatedPricesPlan(
            provider_env={},
            table_name=None,
            skip_reason=f"source bars table {source_table_name} has no cadence metadata",
        )
    source_uid = source_time_index_meta_table_uid(source_meta_table)
    table_name = _model_table_name(
        configured_binance_interpolated_prices_storage(
            source_time_index_meta_table_uid=source_uid,
            source_cadence=source_cadence,
            upsample_frequency_id=frequency_id,
        )
    )
    provider_env = dynamic_provider_env(
        source_time_index_meta_table_uid=source_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=frequency_id,
    )
    if not _revision_contains_table(table_name):
        return DeploymentInterpolatedPricesPlan(
            provider_env=provider_env,
            table_name=table_name,
            skip_reason=f"no committed revision creates {table_name}",
        )
    return DeploymentInterpolatedPricesPlan(provider_env=provider_env, table_name=table_name)


__all__ = [
    "DeploymentInterpolatedPricesPlan",
    "InterpolatedPricesPreparationResult",
    "plan_deployment_interpolated_prices_migration",
    "prepare_interpolated_prices_schema",
]
