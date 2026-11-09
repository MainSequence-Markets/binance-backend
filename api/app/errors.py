"""The shared ms-markets HTTP error boundary, plus this connector's own refusals."""

from fastapi import HTTPException
from msm.api.http import api_error
from msm.api.http import api_http_error as _markets_api_http_error
from msm.api.http import bad_request as bad_request
from msm.api.http import not_found as not_found

from src.account.ownership import AccountOwnedByAnotherError


def api_http_error(exc: Exception) -> HTTPException:
    """Map an exception to the shared error contract; another owner's account is 409 (ADR 0022)."""

    if isinstance(exc, AccountOwnedByAnotherError):
        # Never names the owner.
        return api_error(status_code=409, code="account_owned_by_another", message=str(exc))
    return _markets_api_http_error(exc)


__all__ = ["api_http_error", "bad_request", "not_found"]
