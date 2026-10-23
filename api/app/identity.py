"""The verified caller of the current request.

``create_app()`` installs the Main Sequence SDK request identity, which authenticates every request
before any route runs: the platform-signed caller assertion when hosted, a direct Bearer token
checked against ``MAINSEQUENCE_ENDPOINT`` locally. Routes read that caller with
``request_user_uid()``, which asks ``User.get_logged_user()``; nothing reads identity headers or
``request.state`` for it.
"""

from __future__ import annotations

from msm.api.http import api_error

from mainsequence.client import RequestIdentityError, User


def request_user_uid() -> str:
    """Return the canonical UID of the current request's verified caller.

    The request identity refuses an unauthenticated request before a route runs, so a route always
    finds its caller. A request that reaches a route without one anyway, such as a route the
    deployment admits as public ingress, is refused with 401 instead of being served anonymously.
    """

    try:
        return User.get_logged_user().uid
    except RequestIdentityError as exc:
        raise api_error(
            status_code=401,
            code="unauthenticated",
            message="The request has no authenticated caller.",
        ) from exc


def acting_user_uid() -> str:
    """Return the UID of the person a write is recorded for (ADR 0021).

    A requester-bound request, one another application such as an Agent makes while it works for a
    person, carries that person in the caller assertion; ``User.get_requester()`` returns them and
    the write is recorded against them. Any other request is recorded against its caller. This
    records who acted; it authorizes nothing.
    """

    try:
        requester = User.get_requester()
    except RequestIdentityError as exc:
        raise api_error(
            status_code=401,
            code="unauthenticated",
            message="The request has no authenticated caller.",
        ) from exc
    if requester is not None:
        return requester.uid
    return request_user_uid()
