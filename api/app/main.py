from __future__ import annotations

import logging
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hashlib import sha256

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from mainsequence.client import RequestIdentityError, User
from mainsequence.server.fastapi import install_request_identity

from .caller_context import vouching_callers
from .package_version import package_version
from .routers.accounts import router as accounts_router
from .routers.assets import router as assets_router
from .routers.bar_configurations import router as bar_configurations_router
from .routers.derived_universes import router as derived_universes_router
from .routers.holdings import router as holdings_router
from .routers.operations import router as operations_router
from .routers.portfolio_configurations import router as portfolio_configurations_router
from .routers.project_state import router as project_state_router
from .routers.signal_jobs import router as signal_jobs_router
from .routers.universe_sources import router as universe_sources_router
from .routers.universes import router as universes_router

logger = logging.getLogger(__name__)


def _discovery_cache_scope() -> str:
    """The caller a discovery response's ETag is scoped to.

    A request reaches a discovery route only with a verified caller. The request identity lets
    only OPTIONS requests, and routes a deployment declares as public ingress, through without
    one; those share the anonymous scope.
    """

    try:
        return User.get_logged_user().uid
    except RequestIdentityError:
        return "anonymous"


def create_app(*, attach_runtime: bool = True) -> FastAPI:
    """Create the Binance Connectors API with the Main Sequence request identity installed.

    Every route needs a verified caller unless the deployment declares it in
    ``FASTAPI_PUBLIC_INGRESS`` (the workflow declares none): the platform-signed caller assertion
    when hosted, a direct Bearer token checked against ``MAINSEQUENCE_ENDPOINT`` locally. Routes
    read the caller through ``api.app.identity.request_user_uid()``. Each call returns a new
    application with its own installation.

    A malformed ``BINANCE_CONNECTORS_VOUCHING_CALLERS`` fails creation, so the revision that serves
    keeps serving instead of a revision that silently trusts no caller (ADR 0022).
    """

    vouching_callers()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if attach_runtime:
            from src.assets.msm_runtime import create_api_markets_runtime

            create_api_markets_runtime()
        yield

    application = FastAPI(
        title="Binance Connectors API",
        version=package_version(),
        description=(
            "Capability-oriented API over the existing Binance provider adapters and ms-markets."
        ),
        lifespan=lifespan,
    )

    @application.exception_handler(Exception)
    async def sanitized_unhandled_error(_request: Request, _exc: Exception) -> JSONResponse:
        logger.error(
            "Unhandled Binance API dependency failure.",
            exc_info=(type(_exc), _exc, _exc.__traceback__),
        )
        return JSONResponse(
            status_code=503,
            content={
                "detail": {
                    "code": "dependency_unavailable",
                    "message": "The operation could not be completed by a required service.",
                    "retryable": True,
                }
            },
        )

    @application.middleware("http")
    async def response_boundary_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.endswith("/discovery"):
            digest = sha256(
                f"{application.version}:{request.url.path}:{_discovery_cache_scope()}".encode()
            ).hexdigest()
            response.headers["Cache-Control"] = "private, max-age=0, must-revalidate"
            response.headers["ETag"] = f'"{digest}"'
            response.headers["Vary"] = "Authorization, X-Resource-Release-UID"
        elif (
            "/registration/operations/" in request.url.path
            or request.url.path.startswith("/v1/operations/job-runs/")
            or request.url.path.endswith("/observations")
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    application.include_router(project_state_router)
    application.include_router(assets_router)
    application.include_router(bar_configurations_router)
    application.include_router(derived_universes_router)
    application.include_router(accounts_router)
    application.include_router(holdings_router)
    application.include_router(operations_router)
    application.include_router(signal_jobs_router)
    application.include_router(portfolio_configurations_router)
    application.include_router(universe_sources_router)
    application.include_router(universes_router)

    # Once, after every route is mounted. The SDK verifies each request's caller before the
    # application runs, binds it for User.get_logged_user() and records the declaration that the
    # platform's FastAPI launcher checks before it serves the app.
    install_request_identity(application)

    # Added after the request identity so that CORS stays outermost: a browser caller from an
    # allowed origin can read a 401 or 503 the request identity answers.
    configured_cors_origins = os.getenv(
        "BINANCE_CONNECTORS_CORS_ORIGINS",
        "http://localhost:5174,http://127.0.0.1:5174",
    )
    cors_origins = [
        origin.strip() for origin in configured_cors_origins.split(",") if origin.strip()
    ]
    if cors_origins:
        exact_origins = [origin for origin in cors_origins if "*" not in origin]
        wildcard_origins = [origin for origin in cors_origins if "*" in origin]
        origin_regex = (
            "^(?:"
            + "|".join(re.escape(origin).replace(r"\*", "[^.]+") for origin in wildcard_origins)
            + ")$"
            if wildcard_origins
            else None
        )
        application.add_middleware(
            CORSMiddleware,
            allow_origins=exact_origins,
            allow_origin_regex=origin_regex,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Resource-Release-UID"],
        )
    return application


app = create_app()
