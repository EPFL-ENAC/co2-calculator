/**
 * Issue #3429 — a deployment hides a tool of the home page with
 * APP_TOOL_<NAME>_ENABLED=false. A deployment that sets nothing keeps the
 * three tools, so only the literal "false" may hide one.
 */
import { test, expect } from 'playwright/test';

import { isToolOn } from '../../src/config/runtime';

test('"false" hides the tool', () => {
  expect(isToolOn('false')).toBe(false);
});

test('an empty value or "true" keeps the tool', () => {
  expect(isToolOn('')).toBe(true);
  expect(isToolOn('true')).toBe(true);
});
