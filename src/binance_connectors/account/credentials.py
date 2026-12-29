"""Managed Binance credentials sealed through encrypted model columns."""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

# Keys a person entered through the API or the site.
CREDENTIAL_SOURCE_MANAGED = "managed"

CREDENTIAL_SOURCES = (CREDENTIAL_SOURCE_MANAGED,)

# The encrypted columns.
STORED_CREDENTIAL_COLUMNS = ("api_key", "api_secret")

_MAX_CREDENTIAL_VALUE_LENGTH = 256


class BinanceCredentialsRejectedError(ValueError):
    """Binance rejected the supplied credentials.  The message never echoes provider text."""

    def __init__(self) -> None:
        super().__init__("Binance rejected the supplied credentials.")


class AccountCredentialsMissingError(LookupError):
    """A registration has no stored keys: its owner removed them (ADR 0028)."""

    def __init__(self, account_uid: str) -> None:
        super().__init__(
            f"Binance account registration {account_uid!s} has no stored keys. Its owner stores "
            "the account's keys again."
        )


class StoredCredentialError(RuntimeError):
    """A stored key column holds something this application did not seal; it is never used."""


@dataclass(frozen=True, slots=True, repr=False)
class ResolvedBinanceCredentials:
    """Ephemeral credential values.  Repr is disabled to prevent accidental log disclosure."""

    api_key: str
    secret_key: str


BinanceCredentialInput = ResolvedBinanceCredentials


def submitted_binance_credentials(*, api_key: str, secret_key: str) -> ResolvedBinanceCredentials:
    """Validate credential values a user submitted.  Errors never include the values."""
    values: dict[str, str] = {}
    for field_name, raw_value in (("api_key", api_key), ("secret_key", secret_key)):
        value = (raw_value or "").strip()
        if not value:
            raise ValueError(f"{field_name} must be a non-empty Binance credential.")
        if len(value) > _MAX_CREDENTIAL_VALUE_LENGTH:
            raise ValueError(
                f"{field_name} must be at most {_MAX_CREDENTIAL_VALUE_LENGTH} characters."
            )
        if any(character.isspace() for character in value):
            raise ValueError(f"{field_name} must not contain whitespace.")
        values[field_name] = value
    if values["api_key"] == values["secret_key"]:
        raise ValueError("api_key and secret_key must be different values.")
    return ResolvedBinanceCredentials(api_key=values["api_key"], secret_key=values["secret_key"])


def resolve_credential_input(
    credentials: BinanceCredentialInput,
) -> tuple[ResolvedBinanceCredentials, str]:
    """Return usable values and the ``credential_source`` they are recorded with."""
    if not isinstance(credentials, ResolvedBinanceCredentials):
        raise ValueError("Managed credentials are required.")
    return credentials, CREDENTIAL_SOURCE_MANAGED


def stored_credential_values(
    credentials: ResolvedBinanceCredentials,
    *,
    source: str,
    updated_at: dt.datetime,
    actor_user_uid: str | None,
) -> dict[str, Any]:
    """``ProviderAccountDetails`` column values that store these keys.

    The values are plaintext here and are encrypted by the model's column type when the
    statement that carries them is compiled.
    """
    from binance_connectors.account import api_key_fingerprint

    if source not in (CREDENTIAL_SOURCE_MANAGED,):
        raise ValueError(f"Unsupported credential source {source!r}.")
    return {
        "api_key": credentials.api_key,
        "api_secret": credentials.secret_key,
        "api_key_fingerprint": api_key_fingerprint(credentials.api_key),
        "credential_source": source,
        "credentials_updated_at": updated_at,
        "credentials_updated_by_user_uid": actor_user_uid,
    }


def cleared_credential_values(
    *,
    updated_at: dt.datetime,
    actor_user_uid: str | None,
) -> dict[str, Any]:
    """``ProviderAccountDetails`` column values that remove the stored keys (ADR 0028).

    The owner and the rest of the row stay; the fingerprint stays to say which key was removed.
    """
    return {
        **{column: None for column in STORED_CREDENTIAL_COLUMNS},
        "credentials_updated_at": updated_at,
        "credentials_updated_by_user_uid": actor_user_uid,
    }


def credential_state_columns(table: Any) -> list[Any]:
    """The read-only key flags of a registration read, computed without selecting the keys.

    ``credentials_stored``: both keys are stored. ``credentials_removed``: they are not, which
    only removing the keys leaves (ADR 0028): a registration is always made with its keys.
    """
    stored = table.c.api_key.isnot(None) & table.c.api_secret.isnot(None)
    return [
        stored.label("credentials_stored"),
        (~stored).label("credentials_removed"),
    ]


def registration_columns() -> list[Any]:
    """The detail columns a registration read returns: every column except the encrypted ones.

    The read-only ``credentials_stored`` and ``credentials_removed`` flags report the keys' state
    without carrying them.
    """
    from binance_connectors.account.provider_account_details import ProviderAccountDetails
    from metatables import EncryptedString

    table = ProviderAccountDetails.__table__
    columns = [
        column.label(column.key)
        for column in table.columns
        if not isinstance(column.type, EncryptedString)
    ]
    columns.extend(credential_state_columns(table))
    return columns


def write_stored_credentials(
    context: Any,
    *,
    account_uid: str,
    values: Mapping[str, Any],
) -> None:
    """Update one registration's credential columns through the model, so values are sealed.

    Unlike ``update_model`` this keeps ``None`` values, which is how the transition Secret
    references are cleared.
    """
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import update

    from binance_connectors.account.provider_account_details import ProviderAccountDetails

    table = ProviderAccountDetails.__table__
    statement = (
        update(ProviderAccountDetails)
        .where(table.c.account_uid == account_uid)
        .values({getattr(ProviderAccountDetails, key): value for key, value in values.items()})
    )
    execute_markets_operation(
        compile_markets_statement(statement, context=context, operation="update"),
        context=context,
    )


def _open_stored_value(column: Any, value: Any, *, account_uid: str) -> str:
    from metatables.models.encryption import is_envelope

    if value is None:
        raise AccountCredentialsMissingError(account_uid)
    if not is_envelope(value):
        raise StoredCredentialError(
            f"Binance account registration {account_uid!s} holds a {column.name} value that this "
            "application did not encrypt; it is not used. Rotate the account's keys."
        )
    opened = column.type.process_result_value(value, None)
    if not isinstance(opened, str) or not opened:
        raise StoredCredentialError(
            f"Binance account registration {account_uid!s} holds an empty {column.name}."
        )
    return opened


def load_account_credentials(account_uid: str) -> ResolvedBinanceCredentials:
    """Read one registration's sealed keys and open them in this process.

    The compiled select carries the envelopes back; the column type opens them with the keyring
    the ``BINANCE_CONNECTORS_DATA_KEY`` Secret holds. A process that cannot read that Secret fails
    with ``metatables.EncryptionError``, which names the Secret and nothing else.
    """
    from msm.api.base import operation_result_rows
    from msm.repositories.base import compile_markets_statement, execute_markets_operation
    from sqlalchemy import select

    from binance_connectors.account.provider_account_details import ProviderAccountDetails
    from binance_connectors.runtime import account_runtime_models, start_markets_engine

    runtime = start_markets_engine(models=account_runtime_models())
    table = ProviderAccountDetails.__table__
    statement = (
        select(table.c.api_key, table.c.api_secret)
        .where(table.c.account_uid == account_uid)
        .limit(1)
    )
    rows = operation_result_rows(
        execute_markets_operation(
            compile_markets_statement(statement, context=runtime.context, operation="select"),
            context=runtime.context,
        )
    )
    if not rows:
        raise LookupError(f"Binance account registration {account_uid!s} does not exist.")
    row = rows[0]
    return ResolvedBinanceCredentials(
        api_key=_open_stored_value(table.c.api_key, row.get("api_key"), account_uid=account_uid),
        secret_key=_open_stored_value(
            table.c.api_secret, row.get("api_secret"), account_uid=account_uid
        ),
    )


def resolve_registered_binance_credentials(
    registration: Mapping[str, Any],
) -> ResolvedBinanceCredentials:
    """Open the stored keys of one account registration immediately before building a client."""
    provider_id = str(registration.get("binance_account_id", ""))
    if (
        registration.get("is_paper")
        and provider_id.startswith("spot-")
        and not provider_id.startswith("spot-demo-")
    ):
        raise StoredCredentialError("Register a new Binance Demo account to replace Spot Testnet.")
    return load_account_credentials(str(registration["account_uid"]))


def read_binance_account_or_reject(client: Any) -> Any:
    """Read the Binance account, mapping an authentication failure to a fixed error."""
    from binance_connectors.venue import APIError

    try:
        return client.get_account()
    except APIError as exc:
        if exc.status_code in (401, 403):
            raise BinanceCredentialsRejectedError() from None
        raise


def build_binance_trading_client(
    *,
    credentials: ResolvedBinanceCredentials,
    paper: bool,
):
    """Build a trading client from ephemeral credentials."""
    from binance_connectors.venue import TradingClient

    return TradingClient(
        api_key=credentials.api_key,
        secret_key=credentials.secret_key,
        paper=paper,
    )


def build_binance_historical_data_client(*, credentials: ResolvedBinanceCredentials):
    """Build a stock historical-data client from ephemeral credentials."""
    from binance_connectors.venue import MarketDataClient

    return MarketDataClient()
