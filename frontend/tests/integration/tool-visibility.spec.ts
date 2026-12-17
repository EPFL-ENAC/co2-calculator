/**
 * Issue #3429 — a deployment hides tools of the home page with the
 * APP_TOOL_<NAME>_ENABLED values of /injectEnv.js.
 * The backend mocks are in ``setup/home-module-visibility-mocks.ts``.
 */
import { test, expect, type Page } from 'playwright/test';
import {
  HOME_URL,
  mockHomeBackend,
} from './setup/home-module-visibility-mocks';

// Serve the real /injectEnv.js with more values after it, the way a
// deployment adds APP_* variables.
async function injectValues(page: Page, values: Record<string, string>) {
  await page.route(/\/injectEnv\.js$/, async (route) => {
    const response = await route.fetch();
    const extra = `Object.assign(window.injectedEnvVariable, ${JSON.stringify(values)});`;
    await route.fulfill({
      response,
      body: `${await response.text()}\n${extra}`,
    });
  });
}

test.describe('tool visibility (#3429)', () => {
  test('no value: the home page shows the three tools', async ({ page }) => {
    await mockHomeBackend(page);
    await page.goto(HOME_URL);

    await expect(page.locator('.co2-explorer')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.co2-calculator')).toBeVisible();
    await expect(page.locator('.co2-project-planner')).toBeVisible();
  });

  test('two tools are off: only the Explorer section is drawn', async ({
    page,
  }) => {
    await injectValues(page, {
      APP_TOOL_CALCULATOR_ENABLED: 'false',
      APP_TOOL_PLANNER_ENABLED: 'false',
    });
    await mockHomeBackend(page);
    await page.goto(HOME_URL);

    await expect(page.locator('.co2-explorer')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.co2-calculator')).toHaveCount(0);
    await expect(page.locator('.co2-project-planner')).toHaveCount(0);
  });
});
