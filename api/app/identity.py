"""The verified caller of the current request, and who it acts for.

``create_app()`` installs the Main Sequence SDK request identity, which authenticates every request
before any route runs: the platform-signed caller assertion when hosted, a direct Bearer token
checked against ``MAINSEQUENCE_ENDPOINT`` locally. Once it has verified the caller it also attaches
the request's W3C Baggage, the caller context of tdag-django ADR-0057, to the request's
OpenTelemetry context (``mainsequence`` 9.0.38, its ADR 0040).

Routes read the caller with ``request_user_uid()``, which asks ``User.get_logged_user()``; nothing
reads identity headers or ``request.state`` for it. Only this module reads the caller context,
through ``opentelemetry.baggage``.

Ownership follows the acting owner (ADR 0022): the acting user as ``(uid, uid)``, except when a
caller on the vouching allow-list names an external person in the caller context, who is then
``(gateway, person id)``. Caller context from any other caller is logged and never used.
"""

from __future__ import annotations

import logging

from fastapi import HTTPException
from msm.api.http import api_error
from opentelemetry import baggage

from mainsequence.client import RequestIdentityError, User
from src.account.ownership import AccountOwner

from .caller_context import (
    CONTEXT_PREFIX,
    GATEWAY_KEY_NAME,
    MAX_GATEWAY_UID_LENGTH,
    MAX_USER_UID_LENGTH,
    USER_KEY_NAME,
    vouching_callers,
)

logger = logging.getLogger(__name__)


def request_user_uid() -> str:
    """Return the canonical UID of the current request's verified caller.

    The request identity refuses an unauthenticated request before a route runs, so a route always
    finds its caller. A request that reaches a route without one anyway, such as a route the
    deployment admits as public ingress, is refused with 401 instead of being served anonymously.
    """

    try:
        return User.get_logged_user().uid
    except RequestIdentityError as exc:
        raise unauthenticated() from exc


def requester_uid() -> str | None:
    """Return the UID of the person a requester-bound call works for, or None."""

    try:
        requester = User.get_requester()
    except RequestIdentityError as exc:
        raise unauthenticated() from exc
    return requester.uid if requester is not None else None


def acting_user_uid() -> str:
    """Return the UID of the person a write is recorded for (ADR 0021).

    A requester-bound request, one another application such as an Agent makes while it works for a
    person, carries that person in the caller assertion; ``User.get_requester()`` returns them and
    the write is recorded against them. Any other request is recorded against its caller. This
    records who acted; it authorizes nothing. On a vouched call (ADR 0022) it is the vouching
    caller, because the external person has no Main Sequence user; the owner names the person.
    """

    requester = requester_uid()
    if requester is not None:
        return requester
    return request_user_uid()


def _context_value(value: object, *, max_length: int) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= max_length
        and value.strip() == value
        and value.isprintable()
    )


def _names_an_external_person() -> bool:
    return any(
        key.startswith(CONTEXT_PREFIX)
        and key.endswith((f".{GATEWAY_KEY_NAME}", f".{USER_KEY_NAME}"))
        for key in baggage.get_all()
    )


def acting_owner() -> AccountOwner:
    """Return who an account registered or reached by this request belongs to (ADR 0022).

    - A requester-bound call acts for its requester; the caller context is ignored.
    - A caller on the vouching allow-list that names a person with both keys, through a gateway
      its entry allows, acts for that external person.
    - Such a caller naming a person through another gateway is refused with 403; one key only,
      an empty, oversized or non-printable value, or equal values are refused with 400. A refusal
      never falls back to the caller's own identity.
    - Any other call acts for its caller, as before; caller context it carries is logged as an
      unverified claim and never used.
    """

    requester = requester_uid()
    if requester is not None:
        return AccountOwner.main_sequence_user(requester)
    caller = request_user_uid()
    entry = vouching_callers().get(caller)
    if entry is None:
        if _names_an_external_person():
            logger.info(
                "Ignored caller context from a caller that may not vouch for a person.",
                extra={"caller_uid": caller},
            )
        return AccountOwner.main_sequence_user(caller)
    gateway_uid = baggage.get_baggage(entry.gateway_key)
    user_uid = baggage.get_baggage(entry.user_key)
    if gateway_uid is None and user_uid is None:
        return AccountOwner.main_sequence_user(caller)
    if (
        not _context_value(gateway_uid, max_length=MAX_GATEWAY_UID_LENGTH)
        or not _context_value(user_uid, max_length=MAX_USER_UID_LENGTH)
        or gateway_uid == user_uid
    ):
        raise api_error(
            status_code=400,
            code="caller_context_invalid",
            message="The caller context must name one person with both of its keys.",
        )
    if gateway_uid not in entry.gateway_uids:
        raise api_error(
            status_code=403,
            code="caller_context_untrusted_gateway",
            message="The caller may not vouch for people of this gateway.",
        )
    return AccountOwner(gateway_uid=str(gateway_uid), user_uid=str(user_uid))


def unauthenticated() -> HTTPException:
    return api_error(
        status_code=401,
        code="unauthenticated",
        message="The request has no authenticated caller.",
    )


__all__ = ["acting_owner", "acting_user_uid", "request_user_uid", "requester_uid"]
