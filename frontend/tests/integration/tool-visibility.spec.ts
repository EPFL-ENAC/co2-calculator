/**
 * Issue #3429 — a deployment turns tools off. The workspace-home payload
 * lists the enabled tools, the home page shows only their sections, and a
 * page of a tool that is off sends the user back to the home page.
 * The backend mocks are in ``setup/home-module-visibility-mocks.ts``.
 */
import { test, expect } from 'playwright/test';
import {
  HOME_URL,
  mockHomeBackend,
} from './setup/home-module-visibility-mocks';

const RESULTS_URL = HOME_URL.replace(/home$/, 'results');

test.describe('tool visibility (#3429)', () => {
  test('every tool is on: the home page shows the three sections', async ({
    page,
  }) => {
    await mockHomeBackend(page);
    await page.goto(HOME_URL);

    await expect(page.locator('.co2-explorer')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.co2-calculator')).toBeVisible();
    await expect(page.locator('.co2-project-planner')).toBeVisible();
  });

  test('only the Explorer is on: the other sections are not drawn', async ({
    page,
  }) => {
    await mockHomeBackend(page, ['explorer']);
    await page.goto(HOME_URL);

    await expect(page.locator('.co2-explorer')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.co2-calculator')).toHaveCount(0);
    await expect(page.locator('.co2-project-planner')).toHaveCount(0);
  });

  test('only the Explorer is on: a Calculator page goes back to home', async ({
    page,
  }) => {
    await mockHomeBackend(page, ['explorer']);
    await page.goto(RESULTS_URL);

    await expect(page).toHaveURL(/\/home$/, { timeout: 15000 });
    await expect(page.locator('.co2-explorer')).toBeVisible();
  });
});
