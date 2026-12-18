/**
 * #3218 — a failed save keeps what the user typed.
 *
 * During a database outage the planner put the saved project name back when
 * the save failed, so the typed name was lost under the outage notice. The
 * field now keeps the typed name and says that it is not saved. Leaving the
 * field again saves it.
 */

import { test, expect } from '@playwright/experimental-ct-vue';
import type { Page } from 'playwright/test';
import PlannerProjectInfo from '../../src/components/organisms/planner/PlannerProjectInfo.vue';
import type { SimulatorPlan } from '../../src/stores/simulatorPlans';

const PLAN: SimulatorPlan = {
  id: 41,
  unit_id: 1,
  name: 'Field campaign 2025',
  start_year: null,
  end_year: null,
  is_viewable_by_unit_members: false,
  is_grant_proposal: false,
  created_by: 1,
  created_at: null,
  creator_name: null,
  total_tonnes_co2eq: null,
  grant_total_tonnes_co2eq: null,
};
const TYPED = 'Field campaign 2026';
const NOT_SAVED = 'Not saved. Leave the field to save it again.';

/** Answers the plan PATCH with the given statuses in order; counts calls. */
async function patchAnswers(page: Page, statuses: number[]) {
  const calls = { count: 0 };
  await page.route('**/api/v1/project-plans/41', (route) => {
    const status = statuses[Math.min(calls.count, statuses.length - 1)];
    calls.count += 1;
    if (status === 200) {
      return route.fulfill({ json: { ...PLAN, name: TYPED } });
    }
    return route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'database_unavailable' }),
    });
  });
  // The outage probe: the backend answers, so the 503 was a blip.
  await page.route('**/api/v1/session', (route) => route.fulfill({ json: {} }));
  return calls;
}

async function typeAndLeave(page: Page, text: string) {
  const field = page.getByTestId('planner-name');
  await field.fill(text);
  await field.blur();
}

test('a failed save keeps the typed name and says it is not saved', async ({
  page,
  mount,
}) => {
  const calls = await patchAnswers(page, [503]);
  await mount(PlannerProjectInfo, { props: { plan: PLAN } });

  await typeAndLeave(page, TYPED);

  await expect.poll(() => calls.count).toBe(1);
  await expect(page.getByTestId('planner-name')).toHaveValue(TYPED);
  await expect(page.getByText(NOT_SAVED)).toBeVisible();
});

test('leaving the field again saves the kept name', async ({ page, mount }) => {
  const calls = await patchAnswers(page, [503, 200]);
  await mount(PlannerProjectInfo, { props: { plan: PLAN } });
  await typeAndLeave(page, TYPED);
  await expect(page.getByText(NOT_SAVED)).toBeVisible();

  await page.getByTestId('planner-name').focus();
  await page.getByTestId('planner-name').blur();

  await expect.poll(() => calls.count).toBe(2);
  await expect(page.getByText(NOT_SAVED)).toHaveCount(0);
  await expect(page.getByTestId('planner-name')).toHaveValue(TYPED);
});

test('a successful save shows no mark', async ({ page, mount }) => {
  const calls = await patchAnswers(page, [200]);
  await mount(PlannerProjectInfo, { props: { plan: PLAN } });

  await typeAndLeave(page, TYPED);

  await expect.poll(() => calls.count).toBe(1);
  await expect(page.getByText(NOT_SAVED)).toHaveCount(0);
});
