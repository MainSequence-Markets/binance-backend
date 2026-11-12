"""Binance account registration + holdings snapshot services (ADR 0007 T4/T5).

This is the only layer that performs authenticated Binance access. It:

- signs Binance account requests (HMAC-SHA256 + ``X-MBX-APIKEY``) and reads balances,
- registers the ms-markets ``Account``, its held currency assets and a timestamped holdings
  snapshot in one Markets API call (``registerAccount``, ms-markets ADR 0051),
- writes the project detail row, which stays this connector's own.

A registration (:func:`register_binance_account`) and a holdings sync (:func:`sync_binance_account`)
make the same one Markets call. A sync starts from the registration its caller read once (the
``Account`` and the detail row), sends the account's fields as they are, and writes the detail row
only when a column Binance reports changed.

Security (ADR 0021): each account's Binance API key and secret live in the ``api_key`` and
``api_secret`` columns of its detail row, which are ``EncryptedString`` columns sealed in this process
under the keyring in the ``BINANCE_CONNECTORS_DATA_KEY`` Secret (MetaTables ADR 0025). Writes go
through the model, so the compiled statement leaves the process encrypted; reads decrypt with the
client's ``decrypt_values``. A process that cannot read that Secret fails with a clear error and never
falls back to plaintext, to an environment variable or to a shared Secret. Credentials travel in a
``BinanceCredentials`` value whose ``repr`` shows only the key's fingerprint, are never logged, and
are never placed in ``raw_account_payload``. The public API key is also fingerprinted
(``sha256[:16]``) for the account identity. A key Binance refuses raises
``BinanceCredentialsRejectedError``, whose fixed message carries neither Binance's text nor a key.

Runtime: per ADR 0006 the project MetaTables are registered by the ``metatables`` migration engine;
this module only *attaches* the connector's own tables (``msm.start_engine`` via the existing
runtime helpers), and reaches the ms-markets ``Account``, holdings and ``Asset`` registries through
the Markets API. If the account detail tables are not migrated yet, attachment raises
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
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..http_utils import DEFAULT_USER_AGENT, build_ssl_context
from ..settings import (
    BINANCE_CONNECTORS_DATA_KEY_SECRET_NAME,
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
from .ownership import (
    NO_OWNER_COLUMN_VALUES,
    OWNER_GATEWAY_COLUMN,
    OWNER_USER_COLUMN,
    AccountOwner,
    require_owner_may_register,
)

logger = logging.getLogger(__name__)

# Authenticated account endpoints per family.
_ACCOUNT_ENDPOINT = {
    BINANCE_SPOT_ACCOUNT_FAMILY: (BINANCE_SPOT_API_ROOT_URL, "/api/v3/account"),
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY: (BINANCE_USDM_FUTURES_API_ROOT_URL, "/fapi/v2/account"),
}

_DEFAULT_RECV_WINDOW_MS = 5000
_DEFAULT_TIMEOUT_SECONDS = 15

# Binance error codes that refuse the key itself, from the spot and USDⓈ-M futures error-code
# references. Any other code (a clock outside recvWindow, -1021, included) is not a key refusal.
_CREDENTIAL_REJECTION_CODES = frozenset(
    {
        -1002,  # UNAUTHORIZED: not authorized to execute this request
        -1022,  # INVALID_SIGNATURE: the secret does not sign for this key
        -2014,  # BAD_API_KEY_FMT: API-key format invalid
        -2015,  # REJECTED_MBX_KEY: invalid API-key, IP, or permissions for action
        -2017,  # API_KEYS_LOCKED (USDⓈ-M futures): API keys are locked on this account
    }
)
# Enough for Binance's ``{"code": ..., "msg": ...}`` error body; only its code is read.
_MAX_ERROR_BODY_BYTES = 4096


@dataclass(frozen=True)
class BinanceAccountSnapshot:
    """Parsed result of a signed Binance account read (no secret retained)."""

    account_family: str
    api_key_fingerprint: str
    balances: list[dict[str, Any]]  # [{asset, quantity}, ...] with non-zero total
    raw_payload: dict[str, Any]  # full response sans balances/positions


class BinanceCredentialsRejectedError(ValueError):
    """Binance refused the API key: its format, its secret, its IP list, its permissions or a lock.

    The message is fixed: it never echoes Binance's text, the key or the secret.
    """

    def __init__(self) -> None:
        super().__init__("Binance rejected the API key.")


class CredentialsUnavailableError(RuntimeError):
    """The account's credentials cannot be read: none stored, or the keyring Secret is unavailable.

    The message names the account, the column or the Secret; it never carries a credential value.
    """


class AccountRegistrationConflictError(ValueError):
    """Markets refused the registration (HTTP 409): an asset is registered with another type.

    The message is fixed: Markets' own text names identifiers and asset types, and is not passed on.
    """

    def __init__(self) -> None:
        super().__init__(
            "Main Sequence Markets refused the account registration: it conflicts with a "
            "registered asset or holdings snapshot."
        )


@dataclass(frozen=True, repr=False)
class BinanceCredentials:
    """A Binance API key and secret, held together and redacted everywhere they could be shown."""

    api_key: str
    api_secret: str

    def __post_init__(self) -> None:
        key = str(self.api_key or "").strip()
        secret = str(self.api_secret or "").strip()
        if not key:
            raise ValueError("The Binance API key must be non-empty.")
        if not secret:
            raise ValueError("The Binance API secret must be non-empty.")
        object.__setattr__(self, "api_key", key)
        object.__setattr__(self, "api_secret", secret)

    @property
    def fingerprint(self) -> str:
        """``sha256(api_key)[:16]``: the only credential-derived value that may be shown."""

        return api_key_fingerprint(self.api_key)

    def __repr__(self) -> str:
        return f"BinanceCredentials(fingerprint={self.fingerprint!r})"

    __str__ = __repr__


def is_binance_account_row(row: Mapping[str, Any]) -> bool:
    """True for an ms-markets ``Account`` row this project registered."""

    metadata = row.get("metadata_json") or {}
    identifier = str(row.get("unique_identifier") or "")
    return metadata.get("provider") == "binance" or identifier.endswith(
        ("__BINANCE", "__BINANCE_FUTURES")
    )


def account_family_from_row(row: Mapping[str, Any]) -> str:
    """The account family recorded in the row's metadata, else derived from its identifier."""

    metadata = row.get("metadata_json") or {}
    family = metadata.get("account_family")
    if family:
        return normalize_account_family(str(family))
    return (
        BINANCE_USDM_FUTURES_ACCOUNT_FAMILY
        if str(row.get("unique_identifier") or "").endswith("__BINANCE_FUTURES")
        else BINANCE_SPOT_ACCOUNT_FAMILY
    )


def detail_model_for_family(account_family: str):
    from .binance_account_details import (
        BinanceFuturesAccountDetail,
        BinanceSpotAccountDetails,
    )

    family = normalize_account_family(account_family)
    return (
        BinanceSpotAccountDetails
        if family == BINANCE_SPOT_ACCOUNT_FAMILY
        else BinanceFuturesAccountDetail
    )


def _runtime_context(context: Any = None) -> Any:
    if context is not None:
        return context
    from msm.bootstrap import get_runtime

    return get_runtime().context


def detail_row_has_credentials(row: Mapping[str, Any] | None) -> bool:
    """True when the detail row stores both credential envelopes (no decryption attempted)."""

    if not row:
        return False
    return all(bool(row.get(column)) for column in ("api_key", "api_secret"))


def credentials_from_detail_row(
    row: Mapping[str, Any] | None,
    *,
    detail_model: Any,
    account_uid: str,
) -> BinanceCredentials:
    """Decrypt the credential columns of a detail row through the MetaTables client.

    ``execute_operation`` returns compiled-SQL rows as the API sends them, so the envelopes are
    opened here with ``decrypt_values`` bound to this table and column (MetaTables ADR 0025). A
    stored value that is not an envelope is refused: nothing is ever read as plaintext. A missing
    or unreadable ``BINANCE_CONNECTORS_DATA_KEY`` Secret fails with the Secret's name.
    """

    from metatables import EncryptionError, decrypt_values
    from metatables.encryption import is_envelope

    table_name = str(detail_model.__table__.name)
    if not detail_row_has_credentials(row):
        raise CredentialsUnavailableError(
            f"Binance account {account_uid} has no stored credentials in {table_name}. "
            "Store them with PATCH /v1/accounts/{uid} (api_key and api_secret) or register the "
            "account again."
        )
    assert row is not None
    opened: dict[str, str] = {}
    for column in ("api_key", "api_secret"):
        stored = row[column]
        if not isinstance(stored, str) or not is_envelope(stored):
            raise CredentialsUnavailableError(
                f"Column {column!r} of {table_name} for account {account_uid} does not hold an "
                "encrypted envelope; refusing to use it. Store the credentials again."
            )
        try:
            opened[column] = decrypt_values(
                [stored],
                secret=BINANCE_CONNECTORS_DATA_KEY_SECRET_NAME,
                table=table_name,
                column=column,
            )[0]
        except EncryptionError as exc:
            raise CredentialsUnavailableError(
                f"Cannot decrypt {column!r} of {table_name} for account {account_uid}: "
                f"{exc} (code {exc.code}). This process needs value_reader on the Secret "
                f"{BINANCE_CONNECTORS_DATA_KEY_SECRET_NAME}."
            ) from exc
    return BinanceCredentials(api_key=opened["api_key"], api_secret=opened["api_secret"])


def load_account_credentials(
    *,
    account_uid: str,
    account_family: str,
    context: Any = None,
    detail_row: Mapping[str, Any] | None = None,
) -> BinanceCredentials:
    """Read and decrypt the credentials of a registered account from its detail row.

    ``detail_row`` is the row as stored when the caller has already read it (a sync reads the
    registration once); it is decrypted instead of read again.
    """

    detail_model = detail_model_for_family(account_family)
    if detail_row is None:
        from msm.api.base import operation_result_rows
        from msm.repositories.crud import get_model_by_uid

        rows = operation_result_rows(
            get_model_by_uid(_runtime_context(context), model=detail_model, uid=account_uid)
        )
        detail_row = rows[0] if rows else None
    return credentials_from_detail_row(
        detail_row, detail_model=detail_model, account_uid=account_uid
    )


def credential_column_values(
    credentials: BinanceCredentials,
    *,
    acting_user_uid: str | None,
    when: dt.datetime | None = None,
) -> dict[str, Any]:
    """The detail-row columns a credential write sets; the model encrypts the two secret ones."""

    return {
        "api_key": credentials.api_key,
        "api_secret": credentials.api_secret,
        "api_key_fingerprint": credentials.fingerprint,
        "credentials_updated_at": when or dt.datetime.now(dt.timezone.utc).replace(microsecond=0),
        "credentials_updated_by_user_uid": acting_user_uid,
    }


def store_account_credentials(
    *,
    account_uid: str,
    account_family: str,
    credentials: BinanceCredentials,
    acting_user_uid: str | None,
    context: Any = None,
) -> None:
    """Replace the credentials of an already registered account (compiled UPDATE through the model).

    The caller validates the credentials against Binance first and checks that they resolve to this
    account's identity. The statement's bound values leave the process encrypted; a process without
    the keyring Secret fails before anything is sent.
    """

    from msm.repositories.crud import update_model

    detail_model = detail_model_for_family(account_family)
    update_model(
        _runtime_context(context),
        model=detail_model,
        uid=account_uid,
        values=credential_column_values(credentials, acting_user_uid=acting_user_uid),
        returning=False,
    )


def delete_account_credentials(
    *,
    account_uid: str,
    account_family: str,
    acting_user_uid: str | None,
    context: Any = None,
) -> None:
    """Delete the stored credentials of a registered account (compiled UPDATE through the model).

    Both ``api_key`` and ``api_secret`` become null, so the detail row holds no key value, encrypted
    or not. The row itself, its ``api_key_fingerprint`` (the account identity) and the account's
    holdings history stay; registering the same key again stores new envelopes on the same row.
    ``credentials_updated_at`` and ``credentials_updated_by_user_uid`` record the deletion. The
    owner (ADR 0022) is cleared with the keys, so the next registration claims the account.
    """

    from msm.repositories.crud import update_model

    detail_model = detail_model_for_family(account_family)
    update_model(
        _runtime_context(context),
        model=detail_model,
        uid=account_uid,
        values={
            "api_key": None,
            "api_secret": None,
            "credentials_updated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0),
            "credentials_updated_by_user_uid": acting_user_uid,
            **NO_OWNER_COLUMN_VALUES,
        },
        returning=False,
    )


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
    try:
        with urllib.request.urlopen(
            request, context=build_ssl_context(), timeout=timeout_seconds
        ) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if _is_credentials_rejection(exc):
            raise BinanceCredentialsRejectedError() from None
        raise


def _binance_error_code(exc: urllib.error.HTTPError) -> int | None:
    """The ``code`` of a Binance error body, else ``None``; the body itself is never kept."""

    try:
        payload = json.loads(exc.read(_MAX_ERROR_BODY_BYTES).decode("utf-8"))
    except Exception:
        return None
    code = payload.get("code") if isinstance(payload, dict) else None
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def _is_credentials_rejection(exc: urllib.error.HTTPError) -> bool:
    """True when Binance refused the key: HTTP 401, or a 4xx carrying a key-refusal code.

    A 403 without such a code is Binance's WAF and a 5xx is Binance's side, so both stay
    dependency failures, as do timeouts and network errors (they are not ``HTTPError``).
    """

    if exc.code == 401:
        return True
    return 400 <= exc.code < 500 and _binance_error_code(exc) in _CREDENTIAL_REJECTION_CODES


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
    credentials: BinanceCredentials,
    now_ms: int | None = None,
) -> BinanceAccountSnapshot:
    """Sign and read a Binance account; return parsed balances + raw payload (no secret kept)."""

    family = normalize_account_family(account_family)
    root_url, path = _ACCOUNT_ENDPOINT[family]
    payload = _signed_get(
        root_url=root_url,
        path=path,
        api_key=credentials.api_key,
        api_secret=credentials.api_secret,
        now_ms=now_ms,
    )
    balances = (
        _spot_balances(payload)
        if family == BINANCE_SPOT_ACCOUNT_FAMILY
        else _futures_balances(payload)
    )
    return BinanceAccountSnapshot(
        account_family=family,
        api_key_fingerprint=credentials.fingerprint,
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
    """What a registration or a sync wrote, enough to answer without reading anything back.

    ``account`` is the ``Account`` row Markets answered with. ``detail`` holds the detail-row
    columns this call set, with each credential column replaced by whether it is set.
    """

    account_unique_identifier: str
    account_uid: str
    account_family: str
    detail_table: str
    holdings_set_uid: str
    snapshot_time: dt.datetime
    holdings_rows: int
    account: dict[str, Any]
    detail: dict[str, Any]


@dataclass(frozen=True)
class _MarketsRegistration:
    account: dict[str, Any]
    holdings_set_uid: str
    holdings_rows: int


def plan_binance_account(
    *,
    account_family: str,
    credentials: BinanceCredentials,
) -> dict[str, Any]:
    """Validate credentials against Binance and return a safe, write-free registration plan."""

    family = normalize_account_family(account_family)
    snapshot = read_binance_account(account_family=family, credentials=credentials)
    return {
        "allowed": True,
        "detail": "The Binance credentials are valid and the account can be registered.",
        "account_family": family,
        "account_unique_identifier": build_account_unique_identifier(
            account_family=family,
            api_key=credentials.api_key,
        ),
        "api_key_fingerprint": credentials.fingerprint,
        "balance_count": len(snapshot.balances),
        "can_trade": snapshot.raw_payload.get("canTrade"),
        "blockers": [],
        "warnings": [],
    }


def register_binance_account(
    *,
    account_family: str,
    credentials: BinanceCredentials,
    account_name: str | None = None,
    is_paper: bool = False,
    acting_user_uid: str | None = None,
    owner: AccountOwner | None = None,
    snapshot_time: dt.datetime | None = None,
    now_ms: int | None = None,
) -> AccountRegistrationResult:
    """Register a Binance account and snapshot its holdings (ADR 0007 contract).

    One Markets call (``registerAccount``, ms-markets ADR 0051) creates the ``Account`` or updates
    only its differing fields, creates any held currency asset that is missing, writes only changed
    asset snapshots and writes the holdings at ``snapshot_time``. The project detail row is then
    upserted on the account uid Markets answered with, with the encrypted ``api_key`` and
    ``api_secret`` columns, the key's fingerprint and who stored them (ADR 0021). Registering the
    same key again reactivates the account. Requires the project MetaTables to have been migrated:
    locally with ``metatables --local migrations upgrade --provider src.migrations:migration``, in
    hosted environments by the deployment workflow's migration Job.

    ``owner`` (ADR 0022) is checked against the existing detail row for this key right after
    Binance has accepted it, before any write: an account another owner holds is refused with
    ``AccountOwnedByAnotherError``. A new row, or one without an owner, records ``owner``; the same
    owner registers again unchanged. Without ``owner`` (the CLI) the recorded owner is left as it
    is.
    """

    # Imports are deferred so this module is importable offline; these touch the SDK/runtime.
    from msm.repositories.crud import upsert_model

    from ..assets.msm_runtime import create_futures_markets_runtime, create_spot_markets_runtime

    family = normalize_account_family(account_family)
    snapshot = read_binance_account(account_family=family, credentials=credentials, now_ms=now_ms)
    unique_identifier = build_account_unique_identifier(
        account_family=family, api_key=credentials.api_key
    )
    when = snapshot_time or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    detail_model, values = _detail_table_and_values(
        snapshot, account_unique_identifier=unique_identifier
    )
    values.update(credential_column_values(credentials, acting_user_uid=acting_user_uid, when=when))

    # Attach the runtime (attach-only; tables must be migrated): the Binance detail sidecar this
    # function upserts. The Account, its holdings and the currency Assets are Markets registries,
    # written through the Markets API (ms-markets ADR 0047).
    account_models = [detail_model]
    runtime_ctx = (
        create_spot_markets_runtime(include_categories=False, models=account_models)
        if family == BINANCE_SPOT_ACCOUNT_FAMILY
        else create_futures_markets_runtime(include_categories=False, models=account_models)
    )
    operation_context = _markets_operation_context(runtime_ctx)

    if owner is not None:
        require_owner_may_register(
            _existing_detail_row(operation_context, detail_model, unique_identifier), owner
        )
        values.update(owner.column_values())

    # (1) one Markets call: the account, its held currencies and its holdings. The request carries
    # no metadata: the identifier's suffix names the provider and family, and credentials are
    # columns of the detail row.
    registered = _register_with_markets(
        account={
            "unique_identifier": unique_identifier,
            "account_name": account_name or unique_identifier,
            "is_paper": is_paper,
            "account_is_active": True,
        },
        account_family=family,
        balances=snapshot.balances,
        when=when,
    )
    account_uid = str(registered.account["uid"])

    # (2) the detail row, on the account uid Markets answered with. An upsert, so a repeated or
    # concurrent registration of the same key writes the same row.
    upsert_model(
        operation_context,
        model=detail_model,
        values={"account_uid": account_uid, **values},
        conflict_columns=("account_uid",),
    )
    return _registration_result(
        registered,
        account_unique_identifier=unique_identifier,
        account_family=family,
        detail_model=detail_model,
        detail=values,
        when=when,
    )


def sync_binance_account(
    *,
    account: Mapping[str, Any],
    detail_row: Mapping[str, Any] | None,
    context: Any = None,
    snapshot_time: dt.datetime | None = None,
    now_ms: int | None = None,
) -> AccountRegistrationResult:
    """Capture a registered account's holdings: one Binance read and one Markets call.

    ``account`` (the Markets ``Account`` row) and ``detail_row`` (its detail row as stored,
    credential envelopes included) are the registration as the caller read it; nothing is read
    again. The stored credentials sign the Binance read. The account's fields go to Markets as
    they are, so a sync never changes them: an inactive account stays inactive. The detail row is
    written only when a column Binance reports changed. Markets' call is idempotent on the
    account and ``snapshot_time``, and the detail write sets the same values, so a repeated or
    concurrent sync of the same account succeeds.
    """

    from msm.repositories.crud import update_model

    account_uid = str(account["uid"])
    family = account_family_from_row(account)
    unique_identifier = str(account["unique_identifier"])
    credentials = load_account_credentials(
        account_uid=account_uid, account_family=family, detail_row=detail_row or {}
    )
    if build_account_unique_identifier(account_family=family, api_key=credentials.api_key) != (
        unique_identifier
    ):
        raise CredentialsUnavailableError(
            f"The stored API key of Binance account {account_uid} belongs to another account "
            "identity. Store this account's own key with PATCH /v1/accounts/{uid}."
        )
    snapshot = read_binance_account(account_family=family, credentials=credentials, now_ms=now_ms)
    when = snapshot_time or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    detail_model, values = _detail_table_and_values(
        snapshot, account_unique_identifier=unique_identifier
    )

    registered = _register_with_markets(
        account={
            "unique_identifier": unique_identifier,
            "account_name": str(account["account_name"]),
            "is_paper": bool(account.get("is_paper", False)),
            "account_is_active": bool(account.get("account_is_active", False)),
        },
        account_family=family,
        balances=snapshot.balances,
        when=when,
        registered_account=account,
    )
    changed = _changed_detail_values(detail_model, detail_row or {}, values)
    if changed:
        update_model(
            _runtime_context(context),
            model=detail_model,
            uid=account_uid,
            values=changed,
            returning=False,
        )
    return _registration_result(
        registered,
        account_unique_identifier=unique_identifier,
        account_family=family,
        detail_model=detail_model,
        detail=values,
        when=when,
    )


def _register_with_markets(
    *,
    account: Mapping[str, Any],
    account_family: str,
    balances: Sequence[Mapping[str, Any]],
    when: dt.datetime,
    registered_account: Mapping[str, Any] | None = None,
) -> _MarketsRegistration:
    """Register ``account``, its held currencies and its holdings at ``when`` in one Markets call.

    ``registerAccount`` creates only the missing currency assets and writes only the snapshots
    Markets finds changed; the connector compares nothing itself. ``overwrite`` replaces holdings
    already recorded at ``when``, as the holdings publish always did, so Markets' remaining 409 is
    an asset registered with another type: it becomes ``AccountRegistrationConflictError``.

    The call takes at least one position. An account without balances records an empty holdings
    set instead: one call for ``registered_account`` (a sync), after an ``Account`` upsert for a
    registration.
    """

    positions = _holdings_positions(balances, account_family)
    if not positions:
        if registered_account is None:
            from msm.api.accounts import Account

            registered_account = Account.upsert(**account).model_dump(mode="python")
        return _MarketsRegistration(
            account=dict(registered_account),
            holdings_set_uid=publish_account_holdings(
                account_uid=str(registered_account["uid"]), when=when, rows=[]
            ),
            holdings_rows=0,
        )

    from msm.api.remote import MarketsConflictError

    from ..markets_api import register_account

    try:
        response = register_account(
            {
                "account": dict(account),
                "assets": _currency_assets(positions),
                "holdings_date": when,
                "overwrite": True,
                "positions": positions,
            }
        )
    except MarketsConflictError:
        raise AccountRegistrationConflictError() from None
    return _MarketsRegistration(
        account=response.account.model_dump(mode="python"),
        holdings_set_uid=str(response.holdings_set_uid),
        holdings_rows=len(positions),
    )


def _currency_assets(positions: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The held currency assets, for Markets to create when missing, with their snapshot values."""

    from ..assets.asset_snapshots import build_asset_snapshot_row
    from ..assets.binance_spot import MSM_CURRENCY_ASSET_TYPE

    assets: list[dict[str, Any]] = []
    for position in positions:
        snapshot = build_asset_snapshot_row(asset_identifier=position["asset_identifier"])
        assets.append(
            {
                "unique_identifier": position["asset_identifier"],
                "asset_type": {
                    "asset_type": MSM_CURRENCY_ASSET_TYPE,
                    "display_name": "Currency",
                    "description": "Currency asset.",
                },
                "snapshot": {
                    name: snapshot[name]
                    for name in ("name", "ticker", "exchange_code", "asset_ticker_group_id")
                },
            }
        )
    return assets


def _changed_detail_values(
    detail_model: Any, stored: Mapping[str, Any], values: Mapping[str, Any]
) -> dict[str, Any]:
    """The columns of ``values`` that differ from the stored detail row.

    Rows come back as the MetaTables API sends them, so a datetime column is compared as a
    datetime and a JSON column read as text is parsed first.
    """

    from sqlalchemy import JSON, DateTime

    columns = detail_model.__table__.c
    changed: dict[str, Any] = {}
    for name, value in values.items():
        current = stored.get(name)
        column_type = columns[name].type
        if isinstance(column_type, DateTime) and current is not None:
            current = _utc_datetime(current)
        elif isinstance(column_type, JSON) and isinstance(current, str):
            current = json.loads(current)
        if current != value:
            changed[name] = value
    return changed


def _utc_datetime(value: Any) -> dt.datetime:
    parsed = (
        value
        if isinstance(value, dt.datetime)
        else dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    )
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _registration_result(
    registered: _MarketsRegistration,
    *,
    account_unique_identifier: str,
    account_family: str,
    detail_model: Any,
    detail: Mapping[str, Any],
    when: dt.datetime,
) -> AccountRegistrationResult:
    from .binance_account_details import CREDENTIAL_COLUMNS

    return AccountRegistrationResult(
        account_unique_identifier=account_unique_identifier,
        account_uid=str(registered.account["uid"]),
        account_family=account_family,
        detail_table=detail_model.__metatable_identifier__,
        holdings_set_uid=registered.holdings_set_uid,
        snapshot_time=when,
        holdings_rows=registered.holdings_rows,
        account=registered.account,
        detail={
            name: (bool(value) if name in CREDENTIAL_COLUMNS else value)
            for name, value in detail.items()
        },
    )


def _existing_detail_row(context: Any, detail_model: Any, unique_identifier: str) -> dict[str, Any] | None:
    """The owner columns of the detail row already registered for this account identity, if any."""

    from msm.api.base import operation_result_rows
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    statement = select(
        detail_model.account_uid,
        getattr(detail_model, OWNER_GATEWAY_COLUMN),
        getattr(detail_model, OWNER_USER_COLUMN),
    ).where(detail_model.account_unique_identifier == unique_identifier)
    operation = compile_markets_statement(statement, context=context, operation="select")
    rows = operation_result_rows(execute_markets_operation(operation, context=context))
    return dict(rows[0]) if rows else None


def publish_account_holdings(
    *,
    account_uid: str,
    when: dt.datetime,
    rows: Sequence[Mapping[str, Any]],
) -> str:
    """Publish one holdings snapshot through Markets, replacing the one at ``when``.

    Markets writes the holdings set and its rows in one operation
    (``AccountHoldingsSnapshots.publish``, ms-markets ADR 0047); a snapshot without positions
    only records the set. Returns the holdings set uid. A registration or a sync publishes its
    holdings with ``registerAccount`` and uses this only for an account without balances, which
    that call does not take.
    """

    from msm.api.accounts import AccountHoldingsSet, AccountHoldingsSnapshots

    if not rows:
        return str(AccountHoldingsSet.upsert(account_uid=account_uid, time_index=when).uid)
    snapshot = AccountHoldingsSnapshots.publish(
        account_uid=account_uid,
        holdings_date=when,
        positions=[dict(row) for row in rows],
        overwrite=True,
    )
    if not snapshot or not snapshot.get("holdings_set_uid"):
        raise RuntimeError(f"Account holdings snapshot failed for account {account_uid!r}.")
    return str(snapshot["holdings_set_uid"])


def binance_asset_to_currency_identifier(binance_asset: str, account_family: str) -> str:
    """Pure: a Binance balance symbol → this project's currency ``Asset.unique_identifier`` candidate.

    A Binance *balance* is per-currency (``BTC``, ``USDT``), so it maps to the project's currency
    asset, not a trading pair. Reuses the same identifier builders the asset-registration code uses
    (``<SYMBOL>__BINANCE`` for spot, ``<SYMBOL>__BINANCE_FUTURES`` for USD-M), so a balance and its
    registered asset always agree. This only *builds* the identifier; Markets creates the asset when
    a registration or sync names one that is missing.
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


def _holdings_positions(
    balances: Sequence[Mapping[str, Any]],
    account_family: str,
) -> list[dict[str, Any]]:
    """Map Binance balances to ``AccountHoldings`` position rows, one per held currency.

    Each balance symbol becomes its currency ``Asset.unique_identifier``; the registration call
    that carries the positions also creates any of those assets that is missing. Quantities are
    emitted as positive magnitudes with the sign carried by ``direction`` (1 long / -1 short), per
    the holdings storage contract; a zero balance is no position.
    """

    family = normalize_account_family(account_family)
    positions: list[dict[str, Any]] = []
    for bal in balances:
        quantity = float(bal["quantity"])
        if quantity == 0:
            continue
        positions.append(
            {
                "asset_identifier": binance_asset_to_currency_identifier(bal["asset"], family),
                "quantity": abs(quantity),
                "direction": 1 if quantity > 0 else -1,
                "extra_details": {"binance_asset": bal["asset"]},
            }
        )
    return positions


__all__ = [
    "AccountRegistrationConflictError",
    "AccountRegistrationResult",
    "BinanceAccountSnapshot",
    "BinanceCredentials",
    "BinanceCredentialsRejectedError",
    "CredentialsUnavailableError",
    "account_family_from_row",
    "binance_asset_to_currency_identifier",
    "credential_column_values",
    "credentials_from_detail_row",
    "delete_account_credentials",
    "detail_model_for_family",
    "detail_row_has_credentials",
    "is_binance_account_row",
    "load_account_credentials",
    "plan_binance_account",
    "read_binance_account",
    "register_binance_account",
    "publish_account_holdings",
    "store_account_credentials",
    "sync_binance_account",
]
