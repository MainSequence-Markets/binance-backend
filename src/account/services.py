"""Binance account registration + holdings snapshot services (ADR 0007 T4/T5).

This is the only layer that performs authenticated Binance access. It:

- signs Binance account requests (HMAC-SHA256 + ``X-MBX-APIKEY``) and reads balances,
- registers/updates the ms-markets ``Account`` and the project detail row,
- writes a timestamped holdings snapshot through the ``AccountHoldings`` DataNode.

Security: credentials are read from the MainSequence platform ``Secret`` store by default, never from
environment variables. The API secret is never a function argument that gets logged, never stored in a
MetaTable, and never placed in ``raw_account_payload``. The public API key is only fingerprinted
(``sha256[:16]``) for identity.

Runtime: per ADR 0006 the project MetaTables are registered by the ``metatables`` migration engine;
this module only *attaches* the runtime (``msm.start_engine`` via the existing runtime helpers). If
the account detail tables or the ms-markets Account tables are not migrated yet, attachment raises
``CatalogBootstrapError``. Local development migrates the project tables with
``metatables --local migrations upgrade --provider src.migrations:migration``; hosted environments
are migrated by the deployment workflow's migration Job, and the ms-markets tables by the ms-markets
deployment.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import logging
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..http_utils import DEFAULT_USER_AGENT, build_ssl_context
from ..settings import (
    BINANCE_API_KEY_SECRET_NAME,
    BINANCE_API_SECRET_SECRET_NAME,
    BINANCE_SPOT_API_ROOT_URL,
    BINANCE_USDM_FUTURES_API_ROOT_URL,
    get_platform_secret_value,
)
from . import (
    BINANCE_SPOT_ACCOUNT_FAMILY,
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY,
    account_family_venue,
    api_key_fingerprint,
    build_account_unique_identifier,
    normalize_account_family,
)

logger = logging.getLogger(__name__)

# Authenticated account endpoints per family.
_ACCOUNT_ENDPOINT = {
    BINANCE_SPOT_ACCOUNT_FAMILY: (BINANCE_SPOT_API_ROOT_URL, "/api/v3/account"),
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY: (BINANCE_USDM_FUTURES_API_ROOT_URL, "/fapi/v2/account"),
}

_DEFAULT_RECV_WINDOW_MS = 5000
_DEFAULT_TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class BinanceAccountSnapshot:
    """Parsed result of a signed Binance account read (no secret retained)."""

    account_family: str
    api_key_fingerprint: str
    balances: list[dict[str, Any]]  # [{asset, quantity}, ...] with non-zero total
    raw_payload: dict[str, Any]  # full response sans balances/positions


def resolve_api_keys(
    api_keys: Sequence[str] | None,
    *,
    secret_lookup: Callable[[str], str | None] | None = None,
) -> list[str]:
    """Return the Binance API key(s) to register.

    Uses the explicitly supplied ``api_keys`` when any are non-empty; otherwise falls back to the
    MainSequence platform ``Secret`` named ``BINANCE_API_KEY`` (the shared secret store every other
    connector uses) — not an environment variable. Raises ``ValueError`` when neither is available.

    ``secret_lookup`` may be injected (``name -> value | None``) for offline testing; it defaults to
    ``settings.get_platform_secret_value``.
    """

    keys = [k.strip() for k in (api_keys or []) if k and k.strip()]
    if keys:
        return keys
    lookup = secret_lookup or get_platform_secret_value
    secret_key = (lookup(BINANCE_API_KEY_SECRET_NAME) or "").strip()
    if secret_key:
        return [secret_key]
    raise ValueError(
        "No Binance API key provided. Pass --api-key or create the MainSequence secret "
        f"{BINANCE_API_KEY_SECRET_NAME!r}."
    )


def resolve_api_key(
    api_key: str | None = None,
    *,
    secret_lookup: Callable[[str], str | None] | None = None,
) -> str:
    """Return one Binance API key, defaulting to the ``BINANCE_API_KEY`` platform secret."""

    api_keys = None if api_key is None else [api_key]
    return resolve_api_keys(api_keys, secret_lookup=secret_lookup)[0]


def resolve_api_secret(
    api_key: str,
    *,
    secret_lookup: Callable[[str], str | None] | None = None,
) -> str:
    """Return the API secret for ``api_key`` from the MainSequence platform ``Secret`` store.

    Resolution order (secret **names**, never environment variables): the per-key secret
    ``BINANCE_API_SECRET__<fingerprint>`` first, then the shared ``BINANCE_API_SECRET`` secret, where
    ``<fingerprint>`` is ``sha256(api_key)[:16]``. The secret is never a CLI flag, never read from the
    environment, never logged, and never stored in a MetaTable.

    ``secret_lookup`` may be injected (``name -> value | None``) for offline testing; it defaults to
    ``settings.get_platform_secret_value``.
    """

    lookup = secret_lookup or get_platform_secret_value
    fingerprint = api_key_fingerprint(api_key)
    per_key_name = f"{BINANCE_API_SECRET_SECRET_NAME}__{fingerprint}"
    secret = lookup(per_key_name) or lookup(BINANCE_API_SECRET_SECRET_NAME)
    if not secret:
        raise RuntimeError(
            "Missing Binance API secret. Create the MainSequence secret "
            f"{per_key_name!r} (preferred, per key) or {BINANCE_API_SECRET_SECRET_NAME!r}."
        )
    return secret


def _sign(query: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), query.encode("utf-8"), hashlib.sha256).hexdigest()


def _signed_get(
    *,
    root_url: str,
    path: str,
    api_key: str,
    api_secret: str,
    recv_window_ms: int = _DEFAULT_RECV_WINDOW_MS,
    timeout_seconds: int = _DEFAULT_TIMEOUT_SECONDS,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Perform a signed Binance GET and return the parsed JSON payload."""

    timestamp = now_ms if now_ms is not None else int(time.time() * 1000)
    params = {"timestamp": timestamp, "recvWindow": recv_window_ms}
    query = urllib.parse.urlencode(params)
    signature = _sign(query, api_secret)
    url = f"{root_url}{path}?{query}&signature={signature}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": DEFAULT_USER_AGENT, "X-MBX-APIKEY": api_key},
    )
    with urllib.request.urlopen(
        request, context=build_ssl_context(), timeout=timeout_seconds
    ) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _spot_balances(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for bal in payload.get("balances", []):
        free = float(bal.get("free", 0) or 0)
        locked = float(bal.get("locked", 0) or 0)
        total = free + locked
        if total != 0:
            out.append({"asset": str(bal.get("asset", "")).upper(), "quantity": total})
    return out


def _futures_balances(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for asset in payload.get("assets", []):
        total = float(asset.get("walletBalance", 0) or 0)
        if total != 0:
            out.append({"asset": str(asset.get("asset", "")).upper(), "quantity": total})
    return out


def _strip_balances(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return the payload without bulky balance/position arrays (those become holdings rows)."""

    return {k: v for k, v in payload.items() if k not in ("balances", "assets", "positions")}


def read_binance_account(
    *,
    account_family: str,
    api_key: str | None = None,
    secret_lookup: Callable[[str], str | None] | None = None,
    now_ms: int | None = None,
) -> BinanceAccountSnapshot:
    """Sign and read a Binance account; return parsed balances + raw payload (no secret kept)."""

    family = normalize_account_family(account_family)
    resolved_api_key = resolve_api_key(api_key, secret_lookup=secret_lookup)
    api_secret = resolve_api_secret(resolved_api_key, secret_lookup=secret_lookup)
    root_url, path = _ACCOUNT_ENDPOINT[family]
    payload = _signed_get(
        root_url=root_url, path=path, api_key=resolved_api_key, api_secret=api_secret, now_ms=now_ms
    )
    balances = (
        _spot_balances(payload)
        if family == BINANCE_SPOT_ACCOUNT_FAMILY
        else _futures_balances(payload)
    )
    return BinanceAccountSnapshot(
        account_family=family,
        api_key_fingerprint=api_key_fingerprint(resolved_api_key),
        balances=balances,
        raw_payload=_strip_balances(payload),
    )


def _detail_table_and_values(snapshot: BinanceAccountSnapshot, *, account_unique_identifier: str):
    """Map a parsed snapshot to (detail SQLAlchemy model, upsert values dict) per family."""

    from .binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )

    raw = snapshot.raw_payload
    common = {
        "account_unique_identifier": account_unique_identifier,
        "account_family": snapshot.account_family,
        "venue": account_family_venue(snapshot.account_family),
        "api_key_fingerprint": snapshot.api_key_fingerprint,
        "can_trade": raw.get("canTrade"),
        "can_deposit": raw.get("canDeposit"),
        "can_withdraw": raw.get("canWithdraw"),
        "update_time": _ms_to_utc(raw.get("updateTime")),
        "raw_account_payload": raw,
    }
    if snapshot.account_family == BINANCE_SPOT_ACCOUNT_FAMILY:
        common["account_type"] = raw.get("accountType")
        common.update(
            maker_commission=raw.get("makerCommission"),
            taker_commission=raw.get("takerCommission"),
            buyer_commission=raw.get("buyerCommission"),
            seller_commission=raw.get("sellerCommission"),
            brokered=raw.get("brokered"),
            require_self_trade_prevention=raw.get("requireSelfTradePrevention"),
            permissions=raw.get("permissions"),
        )
        return BinanceSpotAccountDetails, common

    common["account_type"] = "USDM"
    common.update(
        fee_tier=raw.get("feeTier"),
        multi_assets_margin=raw.get("multiAssetsMargin"),
        trade_group_id=raw.get("tradeGroupId"),
    )
    return BinanceFuturesAccountDetail, common


def _markets_operation_context(runtime: Any) -> Any:
    context = getattr(runtime, "context", None)
    if context is not None:
        return context
    from msm.repositories.base import MarketsMetaTableHandle, MarketsRepositoryContext

    if isinstance(runtime, (MarketsRepositoryContext, MarketsMetaTableHandle)):
        return runtime
    raise TypeError(
        f"Expected an ms-markets runtime with a repository context, got {type(runtime).__name__}."
    )


def _ms_to_utc(value: Any) -> dt.datetime | None:
    if value in (None, ""):
        return None
    return dt.datetime.fromtimestamp(int(value) / 1000, tz=dt.timezone.utc)


@dataclass(frozen=True)
class AccountRegistrationResult:
    account_unique_identifier: str
    account_uid: str
    account_family: str
    detail_table: str
    holdings_set_uid: str
    snapshot_time: dt.datetime
    holdings_rows: int


def _required_named_secret(
    secret_name: str,
    *,
    secret_lookup: Callable[[str], str | None] | None = None,
) -> str:
    """Resolve a named platform Secret without exposing its value in errors."""

    name = str(secret_name).strip()
    if not name:
        raise ValueError("Secret reference names must be non-empty.")
    lookup = secret_lookup or get_platform_secret_value
    value = (lookup(name) or "").strip()
    if not value:
        raise LookupError(f"MainSequence Secret {name!r} does not exist or has no value.")
    return value


def _referenced_credential_lookup(
    *,
    api_key_secret_name: str,
    api_secret_secret_name: str,
    secret_lookup: Callable[[str], str | None] | None = None,
) -> tuple[str, Callable[[str], str | None]]:
    """Resolve API credentials and return a lookup compatible with the signed client."""

    api_key = _required_named_secret(api_key_secret_name, secret_lookup=secret_lookup)
    api_secret = _required_named_secret(api_secret_secret_name, secret_lookup=secret_lookup)

    def lookup(requested_name: str) -> str | None:
        if requested_name == BINANCE_API_KEY_SECRET_NAME:
            return api_key
        if requested_name == BINANCE_API_SECRET_SECRET_NAME or requested_name.startswith(
            f"{BINANCE_API_SECRET_SECRET_NAME}__"
        ):
            return api_secret
        return None

    return api_key, lookup


def plan_binance_account(
    *,
    account_family: str,
    api_key_secret_name: str,
    api_secret_secret_name: str,
    secret_lookup: Callable[[str], str | None] | None = None,
) -> dict[str, Any]:
    """Validate referenced credentials and return a safe, write-free registration plan."""

    family = normalize_account_family(account_family)
    api_key, credential_lookup = _referenced_credential_lookup(
        api_key_secret_name=api_key_secret_name,
        api_secret_secret_name=api_secret_secret_name,
        secret_lookup=secret_lookup,
    )
    snapshot = read_binance_account(
        account_family=family,
        api_key=api_key,
        secret_lookup=credential_lookup,
    )
    return {
        "allowed": True,
        "detail": "The Binance credentials are valid and the account can be registered.",
        "account_family": family,
        "account_unique_identifier": build_account_unique_identifier(
            account_family=family,
            api_key=api_key,
        ),
        "balance_count": len(snapshot.balances),
        "can_trade": snapshot.raw_payload.get("canTrade"),
        "blockers": [],
        "warnings": [],
    }


def register_binance_account(
    *,
    account_family: str,
    api_key: str | None = None,
    api_key_secret_name: str | None = None,
    api_secret_secret_name: str | None = None,
    account_name: str | None = None,
    is_paper: bool = False,
    secret_lookup: Callable[[str], str | None] | None = None,
    snapshot_time: dt.datetime | None = None,
    now_ms: int | None = None,
) -> AccountRegistrationResult:
    """Register a Binance account and snapshot its holdings (ADR 0007 contract).

    Always: (1) get-or-create the ``Account`` (upsert on ``unique_identifier``) and upsert the
    project detail row; (2) write one timestamped holdings snapshot. Requires the project MetaTables
    to have been migrated: locally with
    ``metatables --local migrations upgrade --provider src.migrations:migration``, in hosted
    environments by the deployment workflow's migration Job.
    """

    # Imports are deferred so this module is importable offline; these touch the SDK/runtime.
    from msm.api.accounts import Account, AccountHoldingsSet
    from msm.api.base import operation_result_rows
    from msm.data_nodes.accounts import AccountHoldings
    from msm.repositories.crud import upsert_model
    from msm.services import build_account_holdings_frame

    from ..assets.msm_runtime import create_futures_markets_runtime, create_spot_markets_runtime

    family = normalize_account_family(account_family)
    if (api_key_secret_name is None) != (api_secret_secret_name is None):
        raise ValueError(
            "api_key_secret_name and api_secret_secret_name must be provided together."
        )
    credential_lookup = secret_lookup
    if api_key_secret_name is not None and api_secret_secret_name is not None:
        resolved_api_key, credential_lookup = _referenced_credential_lookup(
            api_key_secret_name=api_key_secret_name,
            api_secret_secret_name=api_secret_secret_name,
            secret_lookup=secret_lookup,
        )
    else:
        resolved_api_key = resolve_api_key(api_key, secret_lookup=secret_lookup)
    snapshot = read_binance_account(
        account_family=family,
        api_key=resolved_api_key,
        secret_lookup=credential_lookup,
        now_ms=now_ms,
    )
    unique_identifier = build_account_unique_identifier(
        account_family=family, api_key=resolved_api_key
    )
    when = snapshot_time or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    detail_model, values = _detail_table_and_values(
        snapshot, account_unique_identifier=unique_identifier
    )

    # Attach the runtime (attach-only; tables must be migrated). Spot/futures runtime both attach
    # Account*/Asset tables needed below, plus the Binance detail sidecar this function upserts.
    account_models = [detail_model, "AssetSnapshotsStorage", "AccountHoldingsStorage"]
    runtime_ctx = (
        create_spot_markets_runtime(include_categories=False, models=account_models)
        if family == BINANCE_SPOT_ACCOUNT_FAMILY
        else create_futures_markets_runtime(include_categories=False, models=account_models)
    )
    operation_context = _markets_operation_context(runtime_ctx)

    # (1) get-or-create the account, then upsert the detail row.
    account_values: dict[str, Any] = {
        "unique_identifier": unique_identifier,
        "account_name": account_name or unique_identifier,
        "is_paper": is_paper,
        "account_is_active": True,
    }
    if api_key_secret_name is not None and api_secret_secret_name is not None:
        account_values["metadata_json"] = {
            "provider": "binance",
            "account_family": family,
            "credential_references": {
                "api_key_secret_name": api_key_secret_name,
                "api_secret_secret_name": api_secret_secret_name,
            },
        }
    account = Account.upsert(**account_values)
    upsert_model(
        operation_context,
        model=detail_model,
        values={"account_uid": account.uid, **values},
        conflict_columns=("account_uid",),
    )

    # (2) snapshot holdings keyed by (time_index, account_uid, asset_identifier).
    holdings_set = AccountHoldingsSet.upsert(account_uid=account.uid, time_index=when)
    # Register any held currency that is not in the ms-markets catalog yet, on the spot, so the
    # snapshot records the real balance instead of silently dropping it (resolve-or-register).
    candidate_identifiers = {
        binance_asset_to_currency_identifier(bal["asset"], family) for bal in snapshot.balances
    }
    registered_identifiers = _ensure_currency_assets_registered(candidate_identifiers)
    rows = _holdings_positions(
        snapshot.balances, family, registered_identifiers=registered_identifiers
    )
    holdings_written = 0
    if rows:
        frame = build_account_holdings_frame(
            holdings_date=when,
            account_uid=account.uid,
            holdings_set_uid=holdings_set.uid,
            positions=rows,
        )
        node = AccountHoldings(config=AccountHoldings.default_config())
        node.set_frame(frame)
        error_on_last_update, _ = node.run()
        if error_on_last_update:
            raise RuntimeError(f"Account holdings snapshot failed for {unique_identifier!r}.")
        holdings_written = len(rows)

    return AccountRegistrationResult(
        account_unique_identifier=unique_identifier,
        account_uid=str(account.uid),
        account_family=family,
        detail_table=detail_model.__metatable_identifier__,
        holdings_set_uid=str(holdings_set.uid),
        snapshot_time=when,
        holdings_rows=holdings_written,
    )


def binance_asset_to_currency_identifier(binance_asset: str, account_family: str) -> str:
    """Pure: a Binance balance symbol → this project's currency ``Asset.unique_identifier`` candidate.

    A Binance *balance* is per-currency (``BTC``, ``USDT``), so it maps to the project's currency
    asset, not a trading pair. Reuses the same identifier builders the asset-registration code uses
    (``<SYMBOL>__BINANCE`` for spot, ``<SYMBOL>__BINANCE_FUTURES`` for USD-M), so a balance and its
    registered asset always agree. This only *builds* the candidate; it does not assert the asset is
    registered — ``_fetch_registered_identifiers`` does that.
    """

    family = normalize_account_family(account_family)
    symbol = str(binance_asset).strip().upper()
    if not symbol:
        raise ValueError("binance_asset must be a non-empty symbol.")
    if family == BINANCE_SPOT_ACCOUNT_FAMILY:
        from ..assets.binance_spot import build_currency_unique_identifier

        return build_currency_unique_identifier(symbol)
    from ..assets.binance_usdm_futures import build_futures_currency_unique_identifier

    return build_futures_currency_unique_identifier(symbol)


def _fetch_registered_identifiers(candidate_identifiers: set[str]) -> set[str]:
    """Return the subset of ``candidate_identifiers`` that exist in the ms-markets asset catalog.

    Uses the same batched lookup idiom the asset code uses
    (``search_model(..., in_filters={"unique_identifier": [...]})``). Relies on a markets runtime
    already being attached by the caller (``Asset._active_context()`` self-resolves it).
    """

    candidates = sorted({c for c in candidate_identifiers if c})
    if not candidates:
        return set()

    from msm.api.assets import Asset
    from msm.api.base import operation_result_rows
    from msm.repositories.crud import search_model

    result = search_model(
        Asset._active_context(),
        model=Asset.__table__,
        in_filters={"unique_identifier": candidates},
        limit=max(500, len(candidates)),
    )
    return {Asset.model_validate(row).unique_identifier for row in operation_result_rows(result)}


def _ensure_currency_assets_registered(candidate_identifiers: set[str]) -> set[str]:
    """Get-or-create a currency ``Asset`` for each candidate identifier; return the full registered set.

    Account holdings reference per-currency assets (``DOGE__BINANCE`` for spot,
    ``USDT__BINANCE_FUTURES`` for USD-M). Any candidate not already in the ms-markets catalog is
    registered through the shared project asset registry path so the snapshot records the real
    balance instead of dropping it. Relies on a markets runtime already being attached by the caller.
    """

    candidates = {c for c in candidate_identifiers if c}
    if not candidates:
        return set()

    from ..assets.binance_spot import MSM_CURRENCY_ASSET_TYPE
    from ..assets.msm_asset_registry import (
        MsmAssetRegistrationDefinition,
        MsmAssetTypeDefinition,
        ensure_msm_assets,
    )

    registration = ensure_msm_assets(
        [
            MsmAssetRegistrationDefinition(
                unique_identifier=unique_identifier,
                asset_type=MSM_CURRENCY_ASSET_TYPE,
            )
            for unique_identifier in sorted(candidates)
        ],
        asset_types=[
            MsmAssetTypeDefinition(
                asset_type=MSM_CURRENCY_ASSET_TYPE,
                display_name="Currency",
                description="Currency asset.",
            )
        ],
    )

    missing = sorted(registration.created_assets_by_unique_identifier)
    if missing:
        logger.info(
            "Registered %d previously-unknown currency asset(s) for the holdings snapshot: %s",
            len(missing),
            ", ".join(missing),
        )
    return set(registration.assets_by_unique_identifier)


def _holdings_positions(
    balances: Sequence[Mapping[str, Any]],
    account_family: str,
    *,
    registered_identifiers: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Map Binance balances to ``AccountHoldings`` position rows, resolving + verifying assets.

    Each balance symbol is turned into a currency ``Asset.unique_identifier`` candidate and kept
    only if that asset is actually registered (resolve + verify, never fabricate). Quantities are
    emitted as positive magnitudes with the sign carried by ``direction`` (1 long / -1 short), per
    the holdings storage contract. Unregistered assets are skipped and logged once.

    ``registered_identifiers`` may be injected (set of known ``unique_identifier``s) to make this
    testable offline; when ``None`` the catalog is queried via ``_fetch_registered_identifiers``.
    """

    family = normalize_account_family(account_family)
    candidates = {
        bal["asset"]: binance_asset_to_currency_identifier(bal["asset"], family) for bal in balances
    }
    if registered_identifiers is None:
        registered_identifiers = _fetch_registered_identifiers(set(candidates.values()))

    positions: list[dict[str, Any]] = []
    skipped: list[str] = []
    for bal in balances:
        identifier = candidates[bal["asset"]]
        if identifier not in registered_identifiers:
            skipped.append(bal["asset"])
            continue
        quantity = float(bal["quantity"])
        if quantity == 0:
            continue
        positions.append(
            {
                "asset_identifier": identifier,
                "quantity": abs(quantity),
                "direction": 1 if quantity > 0 else -1,
                "extra_details": {"binance_asset": bal["asset"]},
            }
        )

    if skipped:
        logger.warning(
            "Skipping %d Binance balance(s) with no registered ms-markets asset "
            "(register the asset first): %s",
            len(skipped),
            ", ".join(sorted(skipped)),
        )
    return positions


__all__ = [
    "AccountRegistrationResult",
    "BinanceAccountSnapshot",
    "binance_asset_to_currency_identifier",
    "plan_binance_account",
    "read_binance_account",
    "register_binance_account",
    "resolve_api_key",
    "resolve_api_keys",
    "resolve_api_secret",
]
