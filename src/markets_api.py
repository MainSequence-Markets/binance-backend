"""The connector's one door to MainSequence Markets (ms-markets ADR 0047).

Markets registries (assets, asset types, currency spots, futures, indexes, asset categories and
their memberships, calendars, accounts, holdings, portfolios, signal metadata) and the Markets
tables this connector publishes into (account holdings, asset snapshots) are reached through the
Markets API. :func:`use_markets_api` selects ms-markets' remote row backend for the process, so the
``msm.api`` row calls (``Asset.filter(...)``, ``AssetCategory.replace_memberships(...)``,
``AccountHoldingsSnapshots.publish(...)`` ...) run on the Markets API as this workload, and the
connector holds no grant on ``mainsequence.markets``. Its own tables (namespace
``binance-connectors``) stay on the local MetaTables runtime that
``src.assets.msm_runtime`` attaches.

The helpers below are the set-based reads every module shares: one call per set of identifiers,
never one call per row. No module reads a Markets table with compiled SQL.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

DEFAULT_PAGE_SIZE = 5_000

__all__ = [
    "DEFAULT_PAGE_SIZE",
    "asset_detail",
    "assets_by_uid",
    "assets_by_unique_identifier",
    "category_member_asset_uids",
    "filter_rows",
    "indexes_by_unique_identifier",
    "markets_client",
    "register_account",
    "use_markets_api",
]


def use_markets_api() -> None:
    """Send this process's ms-markets row calls to the Markets API (once per process).

    The Markets API is found in the caller's Environment on the first row call, so a process
    that never touches a Markets registry never needs to see it. The workflow grants every
    workload that does ``reader`` on the ``ms-markets-backend`` branch; ``MARKETS_API_URL``
    selects a local API. Call it before ``msm.start_engine`` so the connector's foreign keys to
    Markets tables are attached as references, not as tables.
    """

    from msm.api.remote import active_remote_backend, use_remote_backend
    from msm.client import LazyRemoteBackend

    if active_remote_backend() is None:
        use_remote_backend(LazyRemoteBackend())


def markets_client() -> Any:
    """The process's ``msm.client.MarketsClient`` (the remote backend's, when one is selected)."""

    from msm.api.remote import active_remote_backend
    from msm.client import MarketsClient

    backend = active_remote_backend()
    client = getattr(backend, "client", None)
    if client is not None:
        return client
    return MarketsClient.from_environment()


def register_account(request: Any) -> Any:
    """Register an account and write one holdings snapshot in one Markets call (ms-markets ADR 0051).

    ``POST /api/v1/account/registration/`` creates only the missing asset types and assets, writes
    only changed asset snapshots, creates the account or updates only its differing fields, and
    writes the holdings, in one transaction. It is idempotent on the account's
    ``unique_identifier`` and ``holdings_date``. Returns ms-markets' ``AccountRegistrationResponse``.
    """

    return markets_client().register_account(request)


def filter_rows(
    row_class: Any,
    *,
    page_size: int = DEFAULT_PAGE_SIZE,
    order_by: str | None = None,
    **filters: Any,
) -> list[Any]:
    """Every row of ``row_class`` matching ``filters``, read in pages of ``page_size``.

    One ``filter`` call per page; a set that fits one page is one call.
    """

    rows: list[Any] = []
    offset = 0
    while True:
        page = row_class.filter(limit=page_size, offset=offset, order_by=order_by, **filters)
        rows.extend(page)
        if len(page) < page_size:
            return rows
        offset += page_size


def _unique_strings(values: Iterable[Any]) -> list[str]:
    return sorted({str(value) for value in values if value not in (None, "")})


def _coerce_uuid(value: Any) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def assets_by_unique_identifier(
    unique_identifiers: Iterable[str],
    *,
    asset_type: str | None = None,
) -> dict[str, Any]:
    """Markets ``Asset`` rows keyed by ``unique_identifier``, in one row call."""

    from msm.api.assets import Asset

    identifiers = _unique_strings(unique_identifiers)
    if not identifiers:
        return {}
    filters: dict[str, Any] = {"unique_identifier__in": identifiers}
    if asset_type is not None:
        filters["asset_type"] = asset_type
    return {
        str(asset.unique_identifier): asset
        for asset in Asset.filter(limit=len(identifiers), **filters)
    }


def assets_by_uid(
    asset_uids: Iterable[uuid.UUID | str],
    *,
    asset_type: str | None = None,
) -> dict[uuid.UUID, Any]:
    """Markets ``Asset`` rows keyed by ``uid``, in one row call."""

    from msm.api.assets import Asset

    uids = _unique_strings(asset_uids)
    if not uids:
        return {}
    filters: dict[str, Any] = {"uid__in": uids}
    if asset_type is not None:
        filters["asset_type"] = asset_type
    return {_coerce_uuid(asset.uid): asset for asset in Asset.filter(limit=len(uids), **filters)}


def indexes_by_unique_identifier(unique_identifiers: Iterable[str]) -> dict[str, Any]:
    """Markets ``Index`` rows keyed by ``unique_identifier``, in one row call."""

    from msm.api.indices import Index

    identifiers = _unique_strings(unique_identifiers)
    if not identifiers:
        return {}
    return {
        str(index.unique_identifier): index
        for index in Index.filter(unique_identifier__in=identifiers, limit=len(identifiers))
    }


def category_member_asset_uids(category_uid: uuid.UUID | str) -> list[uuid.UUID]:
    """The asset uids of one ``AssetCategory``, in membership order."""

    from msm.api.assets import AssetCategoryMembership

    return [
        _coerce_uuid(membership.asset_uid)
        for membership in filter_rows(AssetCategoryMembership, category_uid=str(category_uid))
    ]


def asset_detail(asset_uid: uuid.UUID | str) -> dict[str, Any] | None:
    """One asset with its latest snapshot (``GET /api/v1/asset/{uid}/``); ``None`` when missing.

    The ``Asset`` row carries no snapshot fields (name, ticker ...); the Markets asset detail
    route returns them as ``current_snapshot``.
    """

    from msm.client.client import API_PREFIX

    try:
        return markets_client().request("GET", f"{API_PREFIX}/asset/{asset_uid}/")
    except LookupError:
        return None
