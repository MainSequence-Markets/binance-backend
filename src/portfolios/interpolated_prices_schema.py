"""Schema helpers for the dynamic ``InterpolatedPrices`` storage used by portfolios.

The storage is this connector's own: ``binance_connectors__interpolated_prices__<suffix>`` in the
``binance-connectors`` namespace (ms-markets ADR 0047), built with
``configured_interpolated_prices_storage(..., namespace=, storage_app=, base=)``. Its identity
suffix derives from the source bars table, cadence, upsample frequency and interpolation rule, so
each Environment has its own table. Environments migrated before the move still hold the Markets
copy (``ms_markets__interpolated_prices__<suffix>`` in ``mainsequence.markets``);
:func:`resolve_interpolated_prices_storage` keeps reading and writing it until the provider table
is registered, and ``binance-connectors portfolio move-series`` copies it across.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from .config import DEFAULT_PORTFOLIO_FREQUENCY_ID

PRICE_INTERPOLATION_RULE = "ffill"
DYNAMIC_SOURCE_TIME_INDEX_META_TABLE_UID_ENV = "BINANCE_PORTFOLIO_SOURCE_TIME_INDEX_META_TABLE_UID"
DYNAMIC_SOURCE_CADENCE_ENV = "BINANCE_PORTFOLIO_SOURCE_CADENCE"
DYNAMIC_UPSAMPLE_FREQUENCY_ENV = "BINANCE_PORTFOLIO_UPSAMPLE_FREQUENCY"
DYNAMIC_INTERPOLATION_RULE_ENV = "BINANCE_PORTFOLIO_INTERPOLATION_RULE"
DYNAMIC_MIGRATION_PROVIDER = "src.portfolios.interpolated_prices_migration:migration"


def configured_binance_interpolated_prices_storage(
    *,
    source_time_index_meta_table_uid: str,
    source_cadence: str,
    upsample_frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    intraday_bar_interpolation_rule: str = PRICE_INTERPOLATION_RULE,
) -> type[Any]:
    """Return this connector's interpolation storage for this source (its own namespace)."""

    from msm_portfolios.time_index.prices.storage import (
        configured_interpolated_prices_storage,
    )

    from .series_storage import interpolated_prices_storage_arguments

    arguments = interpolated_prices_storage_arguments(provider_registered=True)
    return configured_interpolated_prices_storage(
        source_time_index_meta_table_uid=str(source_time_index_meta_table_uid),
        source_cadence=str(source_cadence),
        upsample_frequency_id=str(upsample_frequency_id),
        intraday_bar_interpolation_rule=str(intraday_bar_interpolation_rule),
        namespace=arguments["storage_namespace"],
        storage_app=arguments["storage_app"],
        base=arguments["storage_base"],
    )


def markets_binance_interpolated_prices_storage(
    *,
    source_time_index_meta_table_uid: str,
    source_cadence: str,
    upsample_frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    intraday_bar_interpolation_rule: str = PRICE_INTERPOLATION_RULE,
) -> type[Any]:
    """Return the Markets-namespace copy earlier revisions created (``ms_markets__...``)."""

    from msm_portfolios.time_index.prices.storage import (
        configured_interpolated_prices_storage,
    )

    return configured_interpolated_prices_storage(
        source_time_index_meta_table_uid=str(source_time_index_meta_table_uid),
        source_cadence=str(source_cadence),
        upsample_frequency_id=str(upsample_frequency_id),
        intraday_bar_interpolation_rule=str(intraday_bar_interpolation_rule),
    )


def source_time_index_meta_table_uid(source_meta_table: Any) -> str:
    """Return the registered source ``TimeIndexMetaTable`` UID."""

    uid = getattr(source_meta_table, "uid", None)
    if uid in (None, ""):
        raise RuntimeError("Source price TimeIndexMetaTable is missing uid.")
    return str(uid)


def source_cadence_from_meta_table(source_meta_table: Any) -> str:
    """Return the source table cadence recorded in backend metadata."""

    profile = getattr(source_meta_table, "time_indexed_profile", None)
    cadence: Any = None
    if isinstance(profile, Mapping):
        cadence = profile.get("cadence")
    elif profile is not None:
        cadence = getattr(profile, "cadence", None)

    if cadence not in (None, ""):
        return str(cadence).strip().lower()

    cadence = getattr(source_meta_table, "cadence", None)
    if cadence not in (None, ""):
        return str(cadence).strip().lower()

    contract = getattr(source_meta_table, "table_contract", None)
    if isinstance(contract, Mapping):
        authoring = contract.get("authoring")
        if isinstance(authoring, Mapping):
            time_indexed = authoring.get("time_indexed")
            if isinstance(time_indexed, Mapping):
                cadence = time_indexed.get("cadence")
                if cadence not in (None, ""):
                    return str(cadence).strip().lower()

    raise RuntimeError(
        "Registered source price storage is missing backend cadence metadata; "
        "cannot derive the configured interpolated price storage table. "
        f"meta_table_uid={getattr(source_meta_table, 'uid', None)}, "
        f"physical_table_name={getattr(source_meta_table, 'physical_table_name', None)}."
    )


def repair_source_cadence_metadata(
    source_meta_table: Any,
    *,
    expected_cadence: str,
) -> tuple[Any, str, bool]:
    """Ensure the source ``TimeIndexMetaTable`` exposes cadence metadata."""

    try:
        return source_meta_table, source_cadence_from_meta_table(source_meta_table), False
    except RuntimeError as missing_error:
        patch = getattr(source_meta_table, "patch", None)
        if not callable(patch):
            raise missing_error

    patched = patch(cadence=expected_cadence)
    try:
        return patched, source_cadence_from_meta_table(patched), True
    except RuntimeError as patched_error:
        raise RuntimeError(
            "Registered source price storage cadence repair was attempted, but "
            "the backend response still does not expose cadence metadata."
        ) from patched_error


def dynamic_provider_env(
    *,
    source_time_index_meta_table_uid: str,
    source_cadence: str,
    upsample_frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    intraday_bar_interpolation_rule: str = PRICE_INTERPOLATION_RULE,
) -> dict[str, str]:
    """Return the environment used by the dynamic migration provider."""

    return {
        DYNAMIC_SOURCE_TIME_INDEX_META_TABLE_UID_ENV: str(source_time_index_meta_table_uid),
        DYNAMIC_SOURCE_CADENCE_ENV: str(source_cadence),
        DYNAMIC_UPSAMPLE_FREQUENCY_ENV: str(upsample_frequency_id),
        DYNAMIC_INTERPOLATION_RULE_ENV: str(intraday_bar_interpolation_rule),
    }


def dynamic_storage_from_env() -> type[Any]:
    """Build the dynamic interpolation storage class for Alembic autogenerate."""

    source_time_index_meta_table_uid = os.environ.get(DYNAMIC_SOURCE_TIME_INDEX_META_TABLE_UID_ENV)
    source_cadence = os.environ.get(DYNAMIC_SOURCE_CADENCE_ENV)
    if source_time_index_meta_table_uid in (None, "") or source_cadence in (None, ""):
        raise RuntimeError(
            "Dynamic portfolio interpolation migration provider requires "
            f"{DYNAMIC_SOURCE_TIME_INDEX_META_TABLE_UID_ENV} and "
            f"{DYNAMIC_SOURCE_CADENCE_ENV}, the source bars MetaTable UID and cadence. "
            "`binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d` sets "
            "them for the local runtime, and the deployment migration Job "
            "(src/jobs/migrate_binance_connectors.py) sets them for hosted environments."
        )

    return configured_binance_interpolated_prices_storage(
        source_time_index_meta_table_uid=str(source_time_index_meta_table_uid),
        source_cadence=str(source_cadence),
        upsample_frequency_id=os.environ.get(
            DYNAMIC_UPSAMPLE_FREQUENCY_ENV,
            DEFAULT_PORTFOLIO_FREQUENCY_ID,
        ),
        intraday_bar_interpolation_rule=os.environ.get(
            DYNAMIC_INTERPOLATION_RULE_ENV,
            PRICE_INTERPOLATION_RULE,
        ),
    )


def find_time_index_meta_table_by_physical_name(table_name: str) -> Any | None:
    """Return a registered ``TimeIndexMetaTable`` matching ``table_name``."""

    from metatables import TimeIndexMetaTable

    matches = TimeIndexMetaTable.filter_by_body(
        physical_table_name__in=[str(table_name)],
        limit=100,
        offset=0,
    )
    if len(matches) > 1:
        raise RuntimeError(
            "Ambiguous TimeIndexMetaTable physical table lookup for "
            f"{table_name!r}: {[getattr(match, 'uid', None) for match in matches]!r}. "
            "The catalog must contain exactly one active MetaTable row per physical table."
        )
    return matches[0] if matches else None


def find_interpolated_prices_storage_for_source(
    *,
    source_time_index_meta_table_uid: str,
    source_cadence: str,
    upsample_frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
) -> tuple[type[Any], Any | None]:
    """Return the configured storage class and any registered backend row."""

    storage_table = configured_binance_interpolated_prices_storage(
        source_time_index_meta_table_uid=source_time_index_meta_table_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=upsample_frequency_id,
    )
    return (
        storage_table,
        find_time_index_meta_table_by_physical_name(storage_table.__table__.name),
    )


def resolve_interpolated_prices_storage(
    *,
    source_time_index_meta_table_uid: str,
    source_cadence: str,
    upsample_frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    intraday_bar_interpolation_rule: str = PRICE_INTERPOLATION_RULE,
) -> tuple[type[Any], Any | None, bool]:
    """Return ``(storage, registered row, provider)`` for the table interpolation writes.

    This connector's table once it is registered; before that, the Markets copy if an earlier
    revision registered one. Interpolated prices are a deterministic function of the bars, so an
    Environment that migrates the provider table moves to it at once; ``portfolio move-series``
    copies the Markets rows so the first run does not recompute them. With neither registered,
    the provider storage is returned with ``None``.
    """

    arguments = {
        "source_time_index_meta_table_uid": source_time_index_meta_table_uid,
        "source_cadence": source_cadence,
        "upsample_frequency_id": upsample_frequency_id,
        "intraday_bar_interpolation_rule": intraday_bar_interpolation_rule,
    }
    provider = configured_binance_interpolated_prices_storage(**arguments)
    registered = find_time_index_meta_table_by_physical_name(provider.__table__.name)
    if registered is not None:
        return provider, registered, True
    markets = markets_binance_interpolated_prices_storage(**arguments)
    registered = find_time_index_meta_table_by_physical_name(markets.__table__.name)
    if registered is not None:
        return markets, registered, False
    return provider, None, True


def assert_interpolated_prices_storage_registered(
    *,
    source_time_index_meta_table_uid: str,
    source_cadence: str,
    upsample_frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
) -> tuple[type[Any], Any]:
    """Fail clearly if the dynamic interpolation storage was not migrated."""

    storage_table, meta_table, _provider = resolve_interpolated_prices_storage(
        source_time_index_meta_table_uid=source_time_index_meta_table_uid,
        source_cadence=source_cadence,
        upsample_frequency_id=upsample_frequency_id,
    )
    if meta_table is None:
        raise RuntimeError(
            "Configured interpolated price storage is missing: "
            f"{storage_table.__table__.name}. In local development, run "
            "`binance-connectors portfolio prepare-interpolated-prices --frequency-id 1d`; "
            "hosted environments are migrated by the deployment workflow's migration Job once a "
            "committed revision creates the table."
        )

    bind = getattr(storage_table, "_bind_meta_table", None)
    if callable(bind):
        bind(meta_table)
    return storage_table, meta_table


__all__ = [
    "DYNAMIC_INTERPOLATION_RULE_ENV",
    "DYNAMIC_MIGRATION_PROVIDER",
    "DYNAMIC_SOURCE_CADENCE_ENV",
    "DYNAMIC_SOURCE_TIME_INDEX_META_TABLE_UID_ENV",
    "DYNAMIC_UPSAMPLE_FREQUENCY_ENV",
    "PRICE_INTERPOLATION_RULE",
    "assert_interpolated_prices_storage_registered",
    "configured_binance_interpolated_prices_storage",
    "dynamic_provider_env",
    "dynamic_storage_from_env",
    "find_interpolated_prices_storage_for_source",
    "find_time_index_meta_table_by_physical_name",
    "markets_binance_interpolated_prices_storage",
    "resolve_interpolated_prices_storage",
    "repair_source_cadence_metadata",
    "source_cadence_from_meta_table",
    "source_time_index_meta_table_uid",
]
