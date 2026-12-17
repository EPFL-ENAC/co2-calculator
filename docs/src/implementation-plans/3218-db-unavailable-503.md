---
status: delivered
issue: 3218
last_updated: 2026-12-17
summary: Exception handlers were dropped in prod by the OTel stack rebuild; DB outages now answer 503 + Retry-After, the frontend shows a notice instead of a GlitchTip error, and a failed fetch no longer sends the user to /unauthorized.
---

# 3218 — Return HTTP 503 when the database is not available

## Cause

On 2026-11-10 at 01:44 the prod `PATCH /v1/carbon-reports/1070/modules/1/status`
answered 500. The trace shows the pool pre-ping failing (`SSL error:
unexpected eof`), then the reconnect refused by PgBouncer with
`server_login_retry`. `db_unavailable_handler` (since v1.4.19, #2049)
classifies that error as an outage, but it never ran.

Under `opentelemetry-instrument`, `exclude_per_chunk_asgi_spans()` (#2397)
builds `app.middleware_stack` mid-module. Starlette copies
`app.exception_handlers` into `ExceptionMiddleware` at build time, so every
`add_exception_handler()` call placed after it was ignored in prod: DB
outages and permission denials (403) both answered 500. Locally and in
pytest the app is not instrumented, so the handlers worked there.

## Fix

- `backend/app/main.py`: handlers are passed to `FastAPI(exception_handlers=...)`,
  so they exist before any stack is built, whatever the order below.
- `db_unavailable_handler`: `503`, `Retry-After: 30`,
  `{"detail": "database_unavailable"}`, one `event=db_unavailable` log line
  without traceback. Classification is unchanged (connect failure,
  invalidated connection, `explain_db_wait`); statement timeouts and other
  errors stay 500.
- `frontend/src/api/http.ts`: a 503 with `database_unavailable` shows the
  translated notice that names the service ("the database is unavailable,
  not saved, try again") and sends no GlitchTip event. The caller still
  gets the `HTTPError`. A 503 with another detail stays a plain 5xx.
- A failed fetch no longer moves the user (found while testing this fix:
  a workspace switch during the outage showed "403: no reporting year is
  currently open"). See the audit below.

## Audit: a redirect comes from an answer, never from a failure

Four loaders turned a failed fetch into empty data or into "refused", and
the guards then read that data as a fact:

| Loader                            | On failure, before   | Wrong page it caused              |
| --------------------------------- | -------------------- | --------------------------------- |
| `yearConfig.fetchConfiguredYears` | `[]`                 | no-open-year                      |
| `workspace.getUnits`              | `[]`                 | no-unit                           |
| `workspace.getUnit`               | `null`, as for a 403 | landing page, selection dropped   |
| `workspace.fetchWorkspaceHome`    | `null`, as for a 403 | landing page or workspace-refused |

Now `getUnit` and `fetchWorkspaceHome` return `null` only for a 403 or a 404. All four reject on any other failure and keep the last good data.
`workspaceGuard` and `redirectToDefaultRoute` catch the rejection and
return `false`: the navigation stops, and the workspace guard puts back
the selection it had. The http hook already showed the notice.

Each redirect sink and the state it reads, after the fix:

| Sink                                           | Reads                      | Written only by                                         |
| ---------------------------------------------- | -------------------------- | ------------------------------------------------------- |
| `redirectToDefaultRoute` no-unit, no-open-year | units, configured years    | 2xx of `/session`, `users/units`, `year-configuration/` |
| `workspaceGuard` landing, workspace-refused    | unit probe, workspace load | 2xx, or a 403/404 answer                                |
| `WorkspaceSelectorBar` no-open-year            | configured years           | as above                                                |
| `permissionGuard` unauthorized                 | permissions                | 2xx of `/session`, workspace load                       |
| `http.ts` /unauthorized, login                 | a 403 or 401 answer        | the response itself                                     |

Left as they are, out of scope:

- `moduleEnabledGuard` fails open: if the year configuration fetch fails,
  it lets the user in. The backend still enforces access.
- `authGuard`: if `/session` fails with a status other than 401 on the
  first load, the user sees the login page, and the session is not asked
  again until a reload.
- The backoffice and module loaders that return empty data feed no
  redirect.
- On a first load, a guard that stops the navigation leaves a blank page
  under the notice. This needs `/session` to succeed and the next fetch
  to fail.

## Tests

- `test_handlers_survive_opentelemetry_instrument`: re-imports `app.main`
  under the FastAPI instrumentor and reads the handlers from the built
  stack. Fails without the fix.
- `test_db_unavailable_is_503`: adds the incident's `server_login_retry`
  connect error; asserts header, detail and log shape.
- `frontend/tests/unit/database-unavailable-notice.spec.ts`: the notice
  shows, the raw code does not.
- `frontend/tests/unit/workspace-guard-outage.spec.ts`: runs both guards
  against a 503, a 500 and an aborted request, and asserts that the user
  stays on the workspace they had. Two controls: an answered empty year
  list still gives no-open-year, and a 403 still goes to the landing page.

## Not done

- No automatic retry or Retry button: the ky client keeps `retry: 0`.
  A Retry button belongs to each form, which owns the request to resend.
- No PgBouncer in docker-compose; the unit tests feed the bouncer's real
  error text instead.
