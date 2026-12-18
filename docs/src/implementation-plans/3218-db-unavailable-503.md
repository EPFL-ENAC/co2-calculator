---
status: delivered
issue: 3218
last_updated: 2026-12-18
summary: Exception handlers were dropped in prod by the OTel stack rebuild; DB outages now answer 503 + Retry-After, a confirmed outage covers the page with a layer that names the database, and a failed fetch no longer sends the user to another page.
---

# 3218 — Return HTTP 503 when the database is not available

![The outage layer after a save failed with the database down](assets/3218-db-unavailable-notice.png)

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
- A failed load shows "This data could not be loaded", not "not found".
  Only a 404 means "not found" (`hasHttpStatus` in `utils/errors.ts`).

## Outage layer

A notice alone let the user keep clicking on a page that could not save.
A confirmed outage now covers the page (`frontend/src/api/outage.ts`,
`components/layout/OutageLayer.vue`):

1. A 503 with a known detail shows the toast and sends one probe,
   `GET /session`. Parallel failures share the same probe.
2. If the probe answers 503, the layer opens and the toast closes. Any
   answer (2xx or 401) means a blip: the toast was the whole event.
3. The layer is a persistent, maximized dialog. The page stays mounted
   under it. It probes again every 30 seconds while the tab is visible,
   and on "Try again".
4. When the probe answers, the layer closes. After a failed first load,
   nothing was drawn, so the page reloads instead.

A failed `/session` on the first load (`authGuard`) and a failed load on
the first navigation (`workspaceGuard`, `redirectToDefaultRoute`) open the
layer in reload mode. The URL stays. Only a 401 or an anonymous answer
goes to the login page. On the first load, any failure opens the layer
with a generic notice, because nothing else is on screen. Mid-session, a
500 is a bug, not an outage: it keeps the red toast and opens no layer.

Mid-session, the page stays mounted under the layer. The project
planner name used to put the saved name back when its save failed, so the
user lost the typed name under the layer. It now keeps the typed name,
marks the field "Not saved", and saves again when the user leaves the
field. This applies to every failed save, a 403 or a 422 too, not only
an outage. The layer itself makes no promise about typed input, because
each form owns what it does on a failed save.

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
- The backoffice and module loaders that return empty data feed no
  redirect.
- A `/session` call that never answers leaves the first load blank until
  the request times out.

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
  On the first navigation, a failed load opens the layer.
- `frontend/tests/unit/outage-layer.spec.ts`: the probe confirms an
  outage or a blip, parallel failures send one probe, the toast closes
  when the layer opens, "Try again" and the 30-second retry close it, and
  a 500 opens nothing.
- `frontend/tests/unit/auth-guard-outage.spec.ts`: a 503 or no network on
  `/session` keeps the URL and opens the layer, and the session is asked
  again on the next navigation. Controls: a 401 and an anonymous answer
  still go to the login page.
- `frontend/tests/unit/planner-name-save-failure.spec.ts`: a failed name
  save keeps the typed name and marks it "Not saved", leaving the field
  again saves it, and a successful save shows no mark.

## Not done

- No automatic resend of the failed request: the ky client keeps
  `retry: 0`. The layer only waits for the backend. The user saves again,
  because each form owns the request to resend.
- No PgBouncer in docker-compose; the unit tests feed the bouncer's real
  error text instead.
