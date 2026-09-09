from __future__ import annotations

from fastapi import HTTPException


def bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=400, detail={"code": "bad_request", "message": message})


def not_found(message: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"code": "not_found", "message": message})


def api_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, LookupError):
        return not_found(str(exc))
    if isinstance(exc, (TypeError, ValueError)):
        return bad_request(str(exc))
    return HTTPException(
        status_code=503,
        detail={
            "code": "dependency_unavailable",
            "message": "The operation could not be completed by a required service.",
            "retryable": True,
        },
    )
