import { matClose } from '@quasar/extras/material-icons';
import ky, { type Options } from 'ky';
import { Notify } from 'quasar';
import { i18n } from '@/boot/i18n';
import { configureOutageProbe, confirmOutage, openOutage } from './outage';
import { captureError, traceparent } from '@/utils/glitchtip';

declare module 'ky' {
  interface Options {
    /** HTTP status codes for which the default error notification should be suppressed */
    skipErrorCodes?: number[];
  }
}
export type ApiOptions = Options;

export const API_BASE_URL = '/api/v1/';
export const API_LOGIN_URL = '/api/v1/auth/login';
export const API_LOGIN_TEST_URL = '/api/v1/auth/login-test';
// Both session verbs hit the same path; isSessionCheck singles out the
// bootstrap GET, the one 401 that must not bounce to the login page.
export const API_ME_URL = 'session';
export const API_LOGOUT_URL = 'session';
export const loginPageName = '/en/login';

// Each 503 `detail` the backend sends for an outage, and the notice that
// names the service that is down (#3218). A new service adds one entry.
const OUTAGE_NOTICES = new Map<unknown, string>([
  ['database_unavailable', 'database_unavailable_notice'],
]);

/** The JSON `detail` of an error response, or undefined for a non-JSON body. */
async function readDetail(res: Response): Promise<unknown> {
  try {
    const body = (await res.clone().json()) as { detail?: unknown };
    return body.detail;
  } catch {
    return undefined;
  }
}

const isSessionCheck = (u: string, m: string) =>
  /\/session(?:\?.*)?$/.test(u) && m.toUpperCase() === 'GET';

/**
 * Request timeout for every call through this client.
 *
 * ky's own default is **10 s**, and nothing here used to set it — so it was
 * easy to miss that a hard ceiling existed at all. It aborts in the browser
 * regardless of the server still working, which is what #2360 was.
 *
 * **590 s = the OpenShift Route timeout (10 m) minus 10 s.** Deliberately
 * just *under* the router, so on a genuinely stuck request the browser is
 * always the one that gives up first and the failure is attributable: a
 * client abort at ~590 s and a router 504 at 600 s are distinguishable by
 * when they happen. Equal values would collapse them into one symptom.
 *
 * ⚠️ **Coupled to infrastructure.** `haproxy.router.openshift.io/timeout: 10m`
 * is set on the backend Route in all three environments
 * (the dev, stage and prod overlays of the ops repo). If that annotation changes, change this with it — nothing
 * enforces the relationship at build or deploy time.
 *
 * **Applied globally on purpose, not per endpoint.** The first attempt raised
 * it only on the three endpoints with measured cause; a fourth
 * (`carbon-reports/{id}/modules/{m}/{sub}`, #2404) timed out within hours.
 * A hand-maintained list of "known slow" calls is a list that is always out
 * of date, and being wrong means a *user-visible failure on a working
 * backend*. Slowness is a monitoring problem — the latency alerts exist to
 * say "this is too slow"; the client's job is not to guess.
 */
export const REQUEST_TIMEOUT_MS = 590_000;

export const api = ky.create({
  prefixUrl: API_BASE_URL,
  credentials: 'include',
  timeout: REQUEST_TIMEOUT_MS,
  // No retry and no refresh call: the backend renews the session cookie on
  // its own responses (#2943), so a 401 is final and means "log in again".
  retry: 0,
  hooks: {
    beforeRequest: [
      // Propagate the per-navigation trace id so backend OTel spans join the
      // browser's trace — GlitchTip trace_ids become searchable in Tempo (#2372).
      (request) => {
        request.headers.set('traceparent', traceparent());
      },
    ],
    afterResponse: [
      async (req, options, res) => {
        // An unknown 503 detail stays a 5xx below: red toast and GlitchTip.
        const outageNotice =
          res.status === 503
            ? OUTAGE_NOTICES.get(await readDetail(res))
            : undefined;
        if (res.status === 401) {
          // The bootstrap GET answers 200 when anonymous; its 401 means the
          // cookie the browser holds is expired or refused. bootstrap()
          // reads that as "anonymous" and the router guard sends the user
          // to the login page, so no notification and no redirect here.
          if (isSessionCheck(req.url, req.method)) {
            return;
          }
          // ⚠️ KNOWN ISSUE: On 401 (expired tokens), this hook used to
          // redirect directly to API_LOGIN_URL (/api/v1/auth/login), which
          // always initiates the OAuth flow — even when the user was
          // logged in as a test user. Redirect to the frontend /login page
          // instead so the user can choose test vs OAuth login (issue #949).
          Notify.create({
            color: 'warning',
            message: i18n.global.t('session_expired_notice'),
            position: 'top',
            timeout: 5000,
            actions: [{ icon: matClose, color: 'white' }],
          });
          location.replace(loginPageName);
        } else if (res.status === 403) {
          // Caller declared 403 an expected outcome (skipErrorCodes): skip the
          // toast + hard /unauthorized redirect and let it handle the
          // HTTPError itself (e.g. the unit guard's soft redirect, #2369).
          if (((options as ApiOptions).skipErrorCodes ?? []).includes(403)) {
            return;
          }
          // Parse permission error details from response body
          let permissionDetails: {
            path?: string;
            action?: string;
            message?: string;
          } = {};

          try {
            // Clone the response to read the body without consuming it
            const clonedResponse = res.clone();
            let responseBody: {
              detail?: string | { code?: string };
            } | null = null;

            if (!clonedResponse.bodyUsed) {
              try {
                responseBody = (await clonedResponse.json()) as {
                  detail?: string | { code?: string };
                };
              } catch (jsonError) {
                // Response might not be JSON
                console.warn(
                  'Failed to parse error response as JSON:',
                  jsonError,
                );
              }
            }

            const detail = responseBody?.detail;
            // An object detail (e.g. FIELD_NOT_EDITABLE) is a row-level
            // business denial the caller surfaces itself — not a page-access
            // denial, so no redirect: let ky throw to the caller's catch.
            if (typeof detail === 'object' && detail !== null) {
              return;
            }

            // Extract detail from response body
            const errorDetail =
              typeof detail === 'string' && detail
                ? detail
                : 'Permission denied';

            // Try to parse permission path and action from error message
            // Pattern: "Permission denied: {path}.{action} required"
            const permissionDeniedMatch = errorDetail.match(
              /Permission denied:\s*(.+)/i,
            );
            if (permissionDeniedMatch) {
              const reasonText = permissionDeniedMatch[1].trim();
              const pathActionMatch = reasonText.match(
                /^([a-z0-9_.]+)\.([a-z]+)\s+required$/i,
              );
              if (pathActionMatch) {
                permissionDetails = {
                  path: pathActionMatch[1],
                  action: pathActionMatch[2],
                  message: errorDetail,
                };
              } else {
                permissionDetails = {
                  message: errorDetail,
                };
              }
            } else {
              permissionDetails = {
                message: errorDetail,
              };
            }
          } catch (parseError) {
            console.warn('Failed to parse permission error:', parseError);
          }

          // Build query params for the unauthorized page
          const queryParams = new URLSearchParams();
          if (permissionDetails.path) {
            queryParams.set('permission', permissionDetails.path);
          }
          if (permissionDetails.action) {
            queryParams.set('action', permissionDetails.action);
          }

          // Show toast notification before redirecting
          const toastMessage = permissionDetails.message || 'Access denied';
          Notify.create({
            color: 'negative',
            message: toastMessage,
            position: 'top',
            timeout: 3000,
            actions: [{ icon: matClose, color: 'white' }],
          });

          // Redirect immediately - toast will remain visible during navigation
          const queryString = queryParams.toString();
          const redirectUrl = queryString
            ? `/unauthorized?${queryString}`
            : '/unauthorized';
          location.replace(redirectUrl);
        } else if (outageNotice) {
          // An outage, not a bug (#3218): its alert covers it, so no
          // GlitchTip event. The caller still gets the HTTPError: nothing
          // here resets the form that sent it.
          if ((options as ApiOptions).skipErrorCodes?.includes(503)) return;
          // The bootstrap GET is the probe itself: nothing is drawn yet.
          if (isSessionCheck(req.url, req.method)) {
            openOutage(outageNotice, 'reload');
            return;
          }
          const confirmed = confirmOutage(outageNotice);
          if (!confirmed) return;
          const dismiss = Notify.create({
            color: 'warning',
            message: i18n.global.t(outageNotice),
            position: 'top',
            timeout: 10000,
            actions: [{ icon: matClose, color: 'white' }],
          });
          // The layer repeats the notice: one message on screen, not two.
          void confirmed.then((down) => {
            if (down) dismiss();
          });
        } else if (!res.ok) {
          // Capture 5xx in GlitchTip. 4xx is usually client/business-logic
          // (validation, "not found", etc.) and not worth exception noise;
          // 5xx means our backend or infra failed and we want to know.
          // captureError is a fast no-op when no DSN is configured.
          if (res.status >= 500) {
            let body: string | undefined;
            try {
              body = await res.clone().text();
            } catch {
              // Body already consumed elsewhere; not fatal for the report.
            }
            captureError(
              new Error(`HTTP ${res.status} ${req.method} ${req.url}`),
              {
                extra: {
                  status: res.status,
                  statusText: res.statusText,
                  url: req.url,
                  method: req.method,
                  // Truncate to keep events small; full body rarely fits in
                  // GlitchTip's payload limit and isn't usually needed for triage.
                  body: body?.slice(0, 2000),
                },
              },
            );
          }

          const skipCodes = (options as ApiOptions).skipErrorCodes ?? [];
          if (!skipCodes.includes(res.status)) {
            // Surface the backend's error detail when present — the bare status
            // line ("400 Bad Request") doesn't tell the user what to fix.
            let detail: string | undefined;
            try {
              const cloned = res.clone();
              if (!cloned.bodyUsed) {
                const body = (await cloned.json()) as { detail?: unknown };
                if (typeof body?.detail === 'string') {
                  detail = body.detail;
                }
              }
            } catch {
              // Non-JSON body; fall back to the generic status message.
            }
            Notify.create({
              color: 'negative',
              message:
                detail ??
                i18n.global.t('http_error_occurred', {
                  status: res.status,
                  text: res.statusText,
                }),
              position: 'top',
              timeout: 3000,
              actions: [{ icon: matClose, color: 'white' }],
            });
          }
        }
      },
    ],
  },
});

// Above PgBouncer's 120 s query_wait_timeout, so a queued pool still gets
// its 503 back instead of a probe that gives up first.
const OUTAGE_PROBE_TIMEOUT_MS = 150_000;

configureOutageProbe(() =>
  api.get(API_ME_URL, {
    skipErrorCodes: [500, 502, 503, 504],
    timeout: OUTAGE_PROBE_TIMEOUT_MS,
  }),
);

// `typeof import.meta.env !== 'undefined' &&` guards this: this file can be
// loaded by Playwright's component-test collection phase directly in Node,
// without Vite's transform, where `import.meta.env` is plain `undefined` —
// an unguarded `import.meta.env.DEV` throws there.
if (typeof import.meta.env !== 'undefined' && import.meta.env.DEV) {
  window['api'] = api; // Expose for debugging
}
