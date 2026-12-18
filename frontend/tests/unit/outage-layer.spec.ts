/**
 * #3218 — a confirmed outage covers the page, a blip does not.
 *
 * During a database outage every click failed, one notice at a time, so a
 * user kept clicking. A known-outage 503 now sends one /session probe: if
 * it fails too, a full-screen layer covers the page until the backend
 * answers. The page stays mounted under it, so typed input survives.
 */

import { test, expect } from '@playwright/experimental-ct-vue';
import type { Page } from 'playwright/test';
import OutageLayerHarness from './OutageLayerHarness.vue';

const DATABASE_DOWN = {
  status: 503,
  contentType: 'application/json',
  headers: { 'Retry-After': '30' },
  body: JSON.stringify({ detail: 'database_unavailable' }),
};
const NOTICE = /database is temporarily unavailable/;

async function dataAnswers(page: Page, status: 503 | 500) {
  await page.route('**/api/v1/outage-target', (route) =>
    status === 503
      ? route.fulfill(DATABASE_DOWN)
      : route.fulfill({ status: 500, body: 'boom' }),
  );
}

/** Answers /session with `downFor` outages, then 200; counts the calls. */
async function sessionAnswers(page: Page, downFor: number) {
  const calls = { count: 0 };
  await page.route('**/api/v1/session', (route) => {
    calls.count += 1;
    return calls.count <= downFor
      ? route.fulfill(DATABASE_DOWN)
      : route.fulfill({ json: {} });
  });
  return calls;
}

test('an outage the probe confirms covers the page and keeps the input', async ({
  page,
  mount,
}) => {
  await dataAnswers(page, 503);
  await sessionAnswers(page, Infinity);
  const component = await mount(OutageLayerHarness);
  await component.getByTestId('typed').fill('unsaved entry');
  await component.getByTestId('fetch').click();

  await expect(page.getByTestId('outage-layer')).toBeVisible();
  await expect(page.getByTestId('outage-notice')).toHaveText(NOTICE);
  // The layer repeats the notice, so the toast closes.
  await expect(page.locator('.q-notification')).toHaveCount(0);
  await expect(component.getByTestId('typed')).toHaveValue('unsaved entry');
});

test('a blip the probe does not confirm shows the toast only', async ({
  page,
  mount,
}) => {
  await dataAnswers(page, 503);
  const calls = await sessionAnswers(page, 0);
  const component = await mount(OutageLayerHarness);
  await component.getByTestId('fetch').click();

  await expect(page.getByText(NOTICE)).toBeVisible();
  await expect(component.getByTestId('state')).toHaveText('none');
  expect(calls.count).toBe(1);
  await expect(page.getByTestId('outage-layer')).toHaveCount(0);
});

test('parallel outages send one probe and open one layer', async ({
  page,
  mount,
}) => {
  await dataAnswers(page, 503);
  const calls = await sessionAnswers(page, Infinity);
  const component = await mount(OutageLayerHarness, { props: { count: 5 } });
  await component.getByTestId('fetch').click();

  await expect(page.getByTestId('outage-layer')).toHaveCount(1);
  expect(calls.count).toBe(1);
});

test('Try again closes the layer once the backend answers', async ({
  page,
  mount,
}) => {
  await dataAnswers(page, 503);
  await sessionAnswers(page, 1);
  const component = await mount(OutageLayerHarness);
  await component.getByTestId('typed').fill('unsaved entry');
  await component.getByTestId('fetch').click();
  await expect(page.getByTestId('outage-layer')).toBeVisible();

  await page.getByTestId('outage-retry').click();
  await expect(page.getByTestId('outage-layer')).toHaveCount(0);
  await expect(component.getByTestId('typed')).toHaveValue('unsaved entry');
});

test('the layer probes again every 30 seconds', async ({ page, mount }) => {
  await page.clock.install();
  await dataAnswers(page, 503);
  const calls = await sessionAnswers(page, Infinity);
  const component = await mount(OutageLayerHarness);
  await component.getByTestId('fetch').click();
  await expect(page.getByTestId('outage-layer')).toBeVisible();
  expect(calls.count).toBe(1);

  await page.clock.fastForward(30_000);
  await expect.poll(() => calls.count).toBe(2);
  await expect(page.getByTestId('outage-layer')).toBeVisible();
});

test('a 500 is a bug, not an outage: no probe and no layer', async ({
  page,
  mount,
}) => {
  await dataAnswers(page, 500);
  const calls = await sessionAnswers(page, Infinity);
  const component = await mount(OutageLayerHarness);
  await component.getByTestId('fetch').click();

  await expect(page.getByText(/500/)).toBeVisible();
  await expect(component.getByTestId('state')).toHaveText('none');
  expect(calls.count).toBe(0);
});
