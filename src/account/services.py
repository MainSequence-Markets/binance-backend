"""Binance account registration + holdings snapshot services (ADR 0007 T4/T5).

This is the only layer that performs authenticated Binance access. It:

- signs Binance account requests (HMAC-SHA256 + ``X-MBX-APIKEY``) and reads balances,
- registers/updates the ms-markets ``Account`` and the project detail row,
- writes a timestamped holdings snapshot through the ``AccountHoldings`` DataNode.

Security: the API **secret** is read from the environment (never a function argument that gets
logged, never stored in a MetaTable, never placed in ``raw_account_payload``). The public API key is
only fingerprinted (``sha256[:16]``) for identity.

Runtime: per ADR 0006 the project MetaTables are registered by the SDK migration engine; this module
only *attaches* the runtime (``msm.start_engine`` via the existing runtime helpers). If the account
detail tables / Account tables are not migrated yet, attachment raises ``CatalogBootstrapError`` and
the caller is told to run ``mainsequence migrations upgrade --provider migrations:migration --to head``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..http_utils import DEFAULT_USER_AGENT, build_ssl_context
from ..settings import (
    BINANCE_SPOT_API_ROOT_URL,
    BINANCE_USDM_FUTURES_API_ROOT_URL,
)
from . import (
    BINANCE_SPOT_ACCOUNT_FAMILY,
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY,
    account_family_venue,
    api_key_fingerprint,
    build_account_unique_identifier,
    normalize_account_family,
)

# Env var holding the Binance API secret. For multiple accounts, a per-fingerprint variant
# (``BINANCE_API_SECRET__<fingerprint>``) is checked first, then the shared fallback.
BINANCE_API_SECRET_ENV = "BINANCE_API_SECRET"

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
    raw_payload: dict[str, Any]     # full response sans balances/positions


def resolve_api_secret(api_key: str, *, env: Mapping[str, str] | None = None) -> str:
    """Return the API secret for ``api_key`` from the environment.

    Looks up ``BINANCE_API_SECRET__<fingerprint>`` first (per-key), then ``BINANCE_API_SECRET``.
    Never accepts the secret as a caller argument.
    """

    environ = os.environ if env is None else env
    fingerprint = api_key_fingerprint(api_key)
    secret = environ.get(f"{BINANCE_API_SECRET_ENV}__{fingerprint}") or environ.get(
        BINANCE_API_SECRET_ENV
    )
    if not secret:
        raise RuntimeError(
            "Missing Binance API secret. Set "
            f"{BINANCE_API_SECRET_ENV}__{fingerprint} (preferred) or {BINANCE_API_SECRET_ENV} "
            "in the environment before registering this account."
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
    with urllib.request.urlopen(request, context=build_ssl_context(), timeout=timeout_seconds) as resp:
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
    api_key: str,
    env: Mapping[str, str] | None = None,
    now_ms: int | None = None,
) -> BinanceAccountSnapshot:
    """Sign and read a Binance account; return parsed balances + raw payload (no secret kept)."""

    family = normalize_account_family(account_family)
    api_secret = resolve_api_secret(api_key, env=env)
    root_url, path = _ACCOUNT_ENDPOINT[family]
    payload = _signed_get(
        root_url=root_url, path=path, api_key=api_key, api_secret=api_secret, now_ms=now_ms
    )
    balances = (
        _spot_balances(payload)
        if family == BINANCE_SPOT_ACCOUNT_FAMILY
        else _futures_balances(payload)
    )
    return BinanceAccountSnapshot(
        account_family=family,
        api_key_fingerprint=api_key_fingerprint(api_key),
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
    holdings_rows: int


def register_binance_account(
    *,
    account_family: str,
    api_key: str,
    account_name: str | None = None,
    is_paper: bool = False,
    env: Mapping[str, str] | None = None,
    snapshot_time: dt.datetime | None = None,
    now_ms: int | None = None,
) -> AccountRegistrationResult:
    """Register a Binance account and snapshot its holdings (ADR 0007 contract).

    Always: (1) get-or-create the ``Account`` (upsert on ``unique_identifier``) and upsert the
    project detail row; (2) write one timestamped holdings snapshot. Requires the project MetaTables
    to have been migrated (``mainsequence migrations upgrade --provider migrations:migration``).
    """

    # Imports are deferred so this module is importable offline; these touch the SDK/runtime.
    from msm.api.accounts import Account, AccountHoldingsSet
    from msm.api.base import operation_result_rows
    from msm.data_nodes.accounts import AccountHoldings
    from msm.repositories.crud import upsert_model
    from msm.services import build_account_holdings_frame

    from ..assets.msm_runtime import create_futures_markets_runtime, create_spot_markets_runtime

    family = normalize_account_family(account_family)
    snapshot = read_binance_account(account_family=family, api_key=api_key, env=env, now_ms=now_ms)
    unique_identifier = build_account_unique_identifier(account_family=family, api_key=api_key)
    when = snapshot_time or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

    # Attach the runtime (attach-only; tables must be migrated). Spot/futures runtime both attach
    # Account*/Asset tables needed below.
    runtime_ctx = (
        create_spot_markets_runtime(include_categories=False)
        if family == BINANCE_SPOT_ACCOUNT_FAMILY
        else create_futures_markets_runtime(include_categories=False)
    )

    # (1) get-or-create the account, then upsert the detail row.
    account = Account.upsert(
        unique_identifier=unique_identifier,
        account_name=account_name or unique_identifier,
        is_paper=is_paper,
        account_is_active=True,
    )
    detail_model, values = _detail_table_and_values(
        snapshot, account_unique_identifier=unique_identifier
    )
    upsert_model(
        runtime_ctx,
        model=detail_model,
        values={"account_uid": account.uid, **values},
        conflict_columns=("account_uid",),
    )

    # (2) snapshot holdings keyed by (time_index, account_uid, asset_identifier).
    holdings_set = AccountHoldingsSet.upsert(account_uid=account.uid, time_index=when)
    rows = _holdings_positions(snapshot.balances)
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
        error_on_last_update, _ = node.run(debug_mode=True, force_update=True)
        if error_on_last_update:
            raise RuntimeError(
                f"Account holdings snapshot failed for {unique_identifier!r}."
            )
        holdings_written = len(rows)

    return AccountRegistrationResult(
        account_unique_identifier=unique_identifier,
        account_uid=str(account.uid),
        account_family=family,
        detail_table=detail_model.__metatable_identifier__,
        holdings_rows=holdings_written,
    )


def _holdings_positions(balances: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Map Binance balances to AccountHoldings position rows.

    The holdings frame is keyed by ``asset_identifier`` = ``Asset.unique_identifier``. The mapping
    from a Binance balance asset (e.g. ``BTC``) to a registered ms-markets asset identifier is a
    project decision deferred to T5 follow-up; for now the raw Binance asset symbol is carried in
    ``extra_details`` so nothing is lost, and the asset_identifier mapping hook is explicit.
    """

    positions: list[dict[str, Any]] = []
    for bal in balances:
        asset_identifier = _resolve_asset_identifier(bal["asset"])
        if asset_identifier is None:
            continue
        positions.append(
            {
                "asset_identifier": asset_identifier,
                "quantity": float(bal["quantity"]),
                "extra_details": {"binance_asset": bal["asset"]},
            }
        )
    return positions


def _resolve_asset_identifier(binance_asset: str) -> str | None:
    """Resolve a Binance balance asset symbol to a registered ``Asset.unique_identifier``.

    Placeholder hook (ADR 0007 open item): the real mapping must resolve to a registered ms-markets
    asset and skip/warn on unknown assets rather than fabricate. Returns ``None`` to skip until the
    mapping policy is implemented, so registration never emits rows for unregistered assets.
    """

    return None


__all__ = [
    "BINANCE_API_SECRET_ENV",
    "AccountRegistrationResult",
    "BinanceAccountSnapshot",
    "read_binance_account",
    "register_binance_account",
    "resolve_api_secret",
]
