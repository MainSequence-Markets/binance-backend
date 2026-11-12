"""The shared ms-markets HTTP error boundary, plus this connector's own refusals."""

from fastapi import HTTPException
from msm.api.http import api_error
from msm.api.http import api_http_error as _markets_api_http_error
from msm.api.http import bad_request as bad_request
from msm.api.http import not_found as not_found

from src.account.ownership import AccountOwnedByAnotherError
from src.account.services import (
    AccountRegistrationConflictError,
    BinanceCredentialsRejectedError,
)


def api_http_error(exc: Exception) -> HTTPException:
    """Map an exception to the shared error contract; another owner's account is 409 (ADR 0022).

    A key Binance refuses is 400 ``binance_credentials_rejected``, not the shared contract's
    ``bad_request``, so a caller can tell the person their key is wrong. A registration Markets
    refuses as a conflict is 409 ``account_registration_conflict``.
    """

    if isinstance(exc, BinanceCredentialsRejectedError):
        # A fixed message: never Binance's text, the key or the secret.
        return api_error(status_code=400, code="binance_credentials_rejected", message=str(exc))
    if isinstance(exc, AccountOwnedByAnotherError):
        # Never names the owner.
        return api_error(status_code=409, code="account_owned_by_another", message=str(exc))
    if isinstance(exc, AccountRegistrationConflictError):
        # A fixed message: never Markets' text, which names identifiers and asset types.
        return api_error(status_code=409, code="account_registration_conflict", message=str(exc))
    return _markets_api_http_error(exc)


__all__ = ["api_http_error", "bad_request", "not_found"]
