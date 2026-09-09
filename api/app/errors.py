"""Compatibility imports for the shared ms-markets HTTP error boundary."""

from msm.api.http import api_http_error as api_http_error
from msm.api.http import bad_request as bad_request
from msm.api.http import not_found as not_found

__all__ = ["api_http_error", "bad_request", "not_found"]
