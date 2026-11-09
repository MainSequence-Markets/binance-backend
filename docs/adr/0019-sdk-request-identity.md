# ADR 0019: Authenticate Every API Caller Through The SDK Request Identity

Status: Accepted. Since `mainsequence` 9.0.18 the hosted assertion also carries the caller's
`team_uids` and `is_organization_admin`, and the repository requires 9.0.24
([ADR 0020](0020-workload-access-and-table-owning-team.md)). Since SDK 9.0.22 the vendored
`api_surfaces` skill describes the contract below, so the outdated skill text the Context names is
gone. Since [ADR 0022](0022-account-owners-vouched-for-by-trusted-applications.md) the repository
requires `mainsequence` 9.0.38, which also attaches a verified request's W3C Baggage (caller
context) to its OpenTelemetry context; `api/app/identity.py` alone reads it, for `acting_owner()`.

Date: 2026-10-05

## Context

PodDeploymentOrchestrator `3057764` moved caller authentication out of the platform's FastAPI
launcher and into the application. The launcher serves an application only when
`app.state.mainsequence_request_identity` declares `installed`, the caller-authentication mode the
deployment implies, and exactly the deployment's `FASTAPI_PUBLIC_INGRESS` routes. Otherwise startup
fails with `Application request identity is not installed`, and the previous revision keeps serving.

The capability API installed nothing. It read a launcher-injected `request.state.user_uid` in three
places: the project configuration's `request_user_uid`, the owner of an asset registration
operation, and the scope of the discovery `ETag`. So no new revision of `binance-connectors-api`
could start.

The SDK 9.0.6 `api_surfaces` skill vendored under `.agents/` still says handlers read a
platform-injected `request.state.user_uid` and must not call `User.get_logged_user()`. The SDK's
code and the launcher are the current contract.

## Decision

1. `create_app()` mounts every router and then calls
   `mainsequence.server.fastapi.install_request_identity` once. Hosted, the SDK verifies the
   platform-signed caller assertion against the issuer, key URL, release and Environment the backend
   sets on the release. Locally, without deployment markers, it checks a direct Bearer token against
   `MAINSEQUENCE_ENDPOINT/api/v1/users/me/`. There is no unauthenticated mode and no header or
   process-credential fallback.
2. No route is public. The workflow declares no `public_ingress`, so `/health` and the OpenAPI
   document need a caller too. Platform readiness probes use the launcher's own
   `/ms-health-deployment`, which answers outside the application.
3. `request_user_uid()` in `api/app/identity.py` is the routes' one caller lookup. It calls
   `User.get_logged_user()` and answers 401 when no caller is bound. The project configuration
   reports that caller, asset registration operations belong to it, and the discovery `ETag` is
   scoped to it.
4. The application adds its CORS middleware after the installation, so CORS wraps the request
   identity and an allowed browser origin can read a 401 or 503.
5. Authorization and the OpenAPI document do not change.

## Consequences

- The launcher's startup check passes, so a push deploys the API again.
- A hosted revision serves callers only where the backend signs caller assertions for the release
  and the gateway forwards them. Without them every request answers 401, or 503 while the caller
  keys cannot be fetched.
- A local call needs `Authorization: Bearer <access token>` of a user of the backend at the API's
  `MAINSEQUENCE_ENDPOINT`. Development-backend tokens last five minutes.
- Command Center requests already carry a delegated Bearer credential (`fetchFastApi`). The Binance
  monitor's development transport now goes through its dev server's local API proxy, which adds the
  developer's own access token and serves only the page's same-origin requests from this machine
  (binanceconnectorsmonitor `8818f6d`).
- Tests authenticate the way callers do: local Bearer tokens against a loopback stand-in for
  `users/me`, and hosted caller assertions signed by a test key.
- These guarantees cover HTTP. The API serves no WebSocket route. The SDK takes a WebSocket caller
  from the gateway's `X-User-UID` header, which nothing verifies in a local run, so review that
  contract before adding one.

## Rejected Alternatives

- **Declare `/health` as public ingress.** The launcher's health path already serves platform
  readiness outside the application, and public ingress exists for provider callbacks and webhooks.
  A public route only widens the anonymous surface.
- **Keep reading `request.state.user_uid`.** The SDK still sets it, but only as a projection of the
  same caller. One lookup through `User.get_logged_user()` keeps the 401 for a request without a
  bound caller in one place.
- **Install the request identity only when hosted.** The launcher checks the declaration's mode in
  a local run too, and local routes would have no caller to read.

## Verification

On 2026-10-05 the identity was checked with PodDeploymentOrchestrator's own launcher code
(`9d2c0d4`), under the environment tdag-django's `run_knative_fastapi` gives this release
(`FASTAPI_FACTORY_PATH=api.app.main.py`, `FASTAPI_PUBLIC_INGRESS=[]`, assertion mode, test trust
values, only key discovery and the ms-markets runtime attachment replaced). On `eaa1e6e`,
`require_request_identity` and `serve_fastapi` raised `Application request identity is not
installed`; on `0d72b09` both pass. Served by uvicorn through the launcher's runtime app,
`/ms-health-deployment` answered 200 without a caller. Requests without a valid assertion (none,
`X-User-UID` only, garbage, an unpublished key, another release or Environment, expired, with
`X-User-ID`, or a Bearer token) got 401. A signed caller got 200, its UID as `request_user_uid` and
a caller-scoped `ETag`, and a Command Center site origin could read the 401.

Served locally in local mode against the development backend, a `mainsequence auth token` Bearer
got 200 and the developer's UID. No token, `X-User-UID` alone, a token the backend did not issue and
a conflicting `X-User-UID` got 401. Through the monitor's local API proxy, the page's same-origin
requests got 200 and cross-site ones 403. The lifespan's runtime attachment was replaced in that
local run, because the development Environment's hosted MetaTables API was unavailable.

Not verified: a hosted revision. It needs the backend to sign caller assertions for the release and
the gateway to forward them.
