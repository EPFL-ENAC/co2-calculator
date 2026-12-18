/**
 * #3218 — a session call that fails is not "logged out".
 *
 * With the database down, GET /session answered 503 on a cold load and
 * authGuard read the failure as "anonymous": the user landed on the login
 * page. Now the guard aborts the navigation and the outage layer covers
 * the blank screen. Only a 401 or an answer without a user means login.
 */

import { test, expect } from '@playwright/experimental-ct-vue';
import type { Page, Route } from 'playwright/test';
import AuthGuardOutageHarness from './AuthGuardOutageHarness.vue';

const DATABASE_DOWN = {
  status: 503,
  contentType: 'application/json',
  headers: { 'Retry-After': '30' },
  body: JSON.stringify({ detail: 'database_unavailable' }),
};
const LOGIN = { name: 'login', params: { language: 'en' } };

/** Answers each GET /session with the next handler; counts the calls. */
async function sessionAnswers(
  page: Page,
  answers: ((route: Route) => Promise<void>)[],
) {
  const calls = { count: 0 };
  await page.route('**/api/v1/session', (route) => {
    const answer = answers[Math.min(calls.count, answers.length - 1)];
    calls.count += 1;
    return answer(route);
  });
  return calls;
}

async function result(page: Page) {
  const node = page.getByTestId('result');
  await expect(node).not.toHaveText('pending');
  return JSON.parse((await node.textContent()) ?? '');
}

test('a database outage keeps the URL and opens the layer', async ({
  page,
  mount,
}) => {
  await sessionAnswers(page, [(route) => route.fulfill(DATABASE_DOWN)]);
  await mount(AuthGuardOutageHarness);

  expect(await result(page)).toEqual({
    outcomes: [false],
    outage: 'down:reload',
  });
  await expect(page.getByTestId('outage-notice')).toHaveText(
    /database is temporarily unavailable/,
  );
});

test('a failed session call is asked again on the next navigation', async ({
  page,
  mount,
}) => {
  const calls = await sessionAnswers(page, [
    (route) => route.fulfill(DATABASE_DOWN),
    (route) => route.fulfill({ json: {} }),
  ]);
  await mount(AuthGuardOutageHarness, { props: { runs: 2 } });

  expect((await result(page)).outcomes).toEqual([false, LOGIN]);
  expect(calls.count).toBe(2);
});

test('no network opens the layer with the generic notice', async ({
  page,
  mount,
}) => {
  await sessionAnswers(page, [(route) => route.abort()]);
  await mount(AuthGuardOutageHarness);

  expect(await result(page)).toEqual({
    outcomes: [false],
    outage: 'down:reload',
  });
  await expect(page.getByTestId('outage-notice')).toHaveText(
    /server did not answer/,
  );
});

test('an expired cookie (401) still goes to the login page', async ({
  page,
  mount,
}) => {
  await sessionAnswers(page, [
    (route) => route.fulfill({ status: 401, json: { detail: 'expired' } }),
  ]);
  await mount(AuthGuardOutageHarness);

  expect(await result(page)).toEqual({
    outcomes: [LOGIN],
    outage: 'none:close',
  });
});

test('an anonymous answer still goes to the login page', async ({
  page,
  mount,
}) => {
  await sessionAnswers(page, [(route) => route.fulfill({ json: {} })]);
  await mount(AuthGuardOutageHarness);

  expect(await result(page)).toEqual({
    outcomes: [LOGIN],
    outage: 'none:close',
  });
});
