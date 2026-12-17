/**
 * Tool visibility (#3429): a deployment turns the Calculator, the Explorer
 * or the Planner off, and the backend sends the enabled ones. A route that
 * declares a tool is a page of that tool. These tests pin the decision that
 * the workspace guard uses to keep a page of a tool that is off unreachable.
 */

import { test, expect } from 'playwright/test';

import {
  CARBON_PROJECT,
  isRouteToolEnabled,
} from '../../src/constant/carbon-project';

const ALL_TOOLS = Object.values(CARBON_PROJECT);

test('a page of a tool that is on stays reachable', () => {
  for (const tool of ALL_TOOLS) {
    expect(isRouteToolEnabled({ carbonProject: tool }, ALL_TOOLS)).toBe(true);
  }
});

test('a page of a tool that is off is not reachable', () => {
  const explorerOnly = [CARBON_PROJECT.explorer];

  expect(
    isRouteToolEnabled(
      { carbonProject: CARBON_PROJECT.calculator },
      explorerOnly,
    ),
  ).toBe(false);
  expect(
    isRouteToolEnabled({ carbonProject: CARBON_PROJECT.planner }, explorerOnly),
  ).toBe(false);
  expect(
    isRouteToolEnabled(
      { carbonProject: CARBON_PROJECT.explorer },
      explorerOnly,
    ),
  ).toBe(true);
});

test('a shared page declares no tool and stays reachable', () => {
  // Home, documentation and the back-office belong to no tool. A default of
  // "calculator" here would close them when the Calculator is off.
  expect(isRouteToolEnabled({}, [CARBON_PROJECT.explorer])).toBe(true);
  expect(isRouteToolEnabled(undefined, [])).toBe(true);
});

test('no page of a tool is reachable before the backend gives the list', () => {
  for (const tool of ALL_TOOLS) {
    expect(isRouteToolEnabled({ carbonProject: tool }, [])).toBe(false);
  }
});
