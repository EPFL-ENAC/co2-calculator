/**
 * #3218 — a failed fetch must never decide where the user goes.
 *
 * During a database outage a user switched workspace and landed on
 * "403: no reporting year is currently open". The year list fetch failed,
 * the store turned the failure into an empty list, and the guards read
 * that empty list as "no open year" (and an empty unit list as "no unit",
 * and a failed workspace load as "refused", which also dropped the saved
 * selection). Now the guard aborts the navigation: the user stays on the
 * page, keeps the workspace they had, and sees the outage notice.
 */

import { test, expect } from '@playwright/experimental-ct-vue';
import type { Page } from 'playwright/test';
import WorkspaceGuardOutageHarness from './WorkspaceGuardOutageHarness.vue';

const API = '**/api/v1';
const OPEN_YEARS = [
  { year: 2025, is_started: true, updated_at: '2025-01-01T00:00:00Z' },
];
const DATABASE_DOWN = {
  status: 503,
  contentType: 'application/json',
  headers: { 'Retry-After': '30' },
  body: JSON.stringify({ detail: 'database_unavailable' }),
};

async function yearsAnswer(page: Page, ok: boolean, rows = OPEN_YEARS) {
  await page.route(`${API}/year-configuration/`, (route) =>
    ok ? route.fulfill({ json: rows }) : route.fulfill(DATABASE_DOWN),
  );
}

// A mid-session 503 sends one /session probe (outage.ts): it answers, so
// these tests see the toast and no outage layer.
test.beforeEach(async ({ page }) => {
  await page.route(`${API}/session`, (route) => route.fulfill({ json: {} }));
});

function stayed(params = '1-unit-a') {
  return { outcome: false, years: 1, units: 2, params, unit: 1 };
}

test('landing: a failed year list is not "no open year"', async ({
  page,
  mount,
}) => {
  await yearsAnswer(page, false);
  const component = await mount(WorkspaceGuardOutageHarness, {
    props: { guard: 'landing' },
  });
  await expect(component).not.toHaveText('pending');
  expect(JSON.parse((await component.textContent()) ?? '')).toEqual(stayed());
  await expect(
    page.getByText(/database is temporarily unavailable/),
  ).toBeVisible();
});

test('landing: a failed unit list is not "no unit"', async ({
  page,
  mount,
}) => {
  await page.route(`${API}/users/units`, (route) =>
    route.fulfill({ status: 500, body: 'boom' }),
  );
  await yearsAnswer(page, true);
  const component = await mount(WorkspaceGuardOutageHarness, {
    props: { guard: 'landing', noUnits: true },
  });
  await expect(component).not.toHaveText('pending');
  expect(JSON.parse((await component.textContent()) ?? '')).toMatchObject({
    outcome: false,
    units: 0,
  });
});

test('landing: an answered empty year list still means "no open year"', async ({
  page,
  mount,
}) => {
  await yearsAnswer(page, true, []);
  const component = await mount(WorkspaceGuardOutageHarness, {
    props: { guard: 'landing' },
  });
  await expect(component).not.toHaveText('pending');
  expect(JSON.parse((await component.textContent()) ?? '').outcome).toEqual({
    name: 'unauthorized',
    query: { reason: 'no-open-year' },
  });
});

test('workspace switch: a failed year list keeps the user where they are', async ({
  page,
  mount,
}) => {
  await yearsAnswer(page, false);
  const component = await mount(WorkspaceGuardOutageHarness, {
    props: { guard: 'workspace' },
  });
  await expect(component).not.toHaveText('pending');
  expect(JSON.parse((await component.textContent()) ?? '')).toEqual(stayed());
});

test('workspace switch: a failed workspace load is not a refusal', async ({
  page,
  mount,
}) => {
  await yearsAnswer(page, true);
  await page.route(`${API}/workspace/2/2025/home`, (route) =>
    route.fulfill(DATABASE_DOWN),
  );
  const component = await mount(WorkspaceGuardOutageHarness, {
    props: { guard: 'workspace' },
  });
  await expect(component).not.toHaveText('pending');
  expect(JSON.parse((await component.textContent()) ?? '')).toEqual(stayed());
});

test('workspace switch: a unit probe that never answers is not a refusal', async ({
  page,
  mount,
}) => {
  await yearsAnswer(page, true);
  await page.route(`${API}/units/3`, (route) => route.abort());
  const component = await mount(WorkspaceGuardOutageHarness, {
    props: { guard: 'workspace', toUnit: '3-unit-c' },
  });
  await expect(component).not.toHaveText('pending');
  expect(JSON.parse((await component.textContent()) ?? '')).toEqual(stayed());
});

test('workspace switch: a refused workspace still goes to the landing page', async ({
  page,
  mount,
}) => {
  await yearsAnswer(page, true);
  await page.route(`${API}/workspace/2/2025/home`, (route) =>
    route.fulfill({ status: 403, json: { detail: 'Forbidden' } }),
  );
  const component = await mount(WorkspaceGuardOutageHarness, {
    props: { guard: 'workspace' },
  });
  await expect(component).not.toHaveText('pending');
  const state = JSON.parse((await component.textContent()) ?? '');
  expect(state.outcome).toMatchObject({ name: 'home-landing' });
  expect(state.params).toBeNull();
});

test('first navigation: a failed load opens the outage layer', async ({
  page,
  mount,
}) => {
  await yearsAnswer(page, false);
  const component = await mount(WorkspaceGuardOutageHarness, {
    props: { guard: 'workspace', firstNavigation: true },
  });
  await expect(component).not.toHaveText('pending');
  // Nothing is drawn behind it, so recovery reloads the page.
  expect(JSON.parse((await component.textContent()) ?? '')).toEqual({
    ...stayed(),
    outage: 'down:reload',
  });
});

test('first navigation: a failed landing opens the outage layer', async ({
  page,
  mount,
}) => {
  await yearsAnswer(page, false);
  const component = await mount(WorkspaceGuardOutageHarness, {
    props: { guard: 'landing', firstNavigation: true },
  });
  await expect(component).not.toHaveText('pending');
  expect(JSON.parse((await component.textContent()) ?? '')).toEqual({
    ...stayed(),
    outage: 'down:reload',
  });
});
