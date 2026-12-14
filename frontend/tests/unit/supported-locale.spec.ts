/**
 * The `locale` cookie is client input (CodeAuditor run of 2026-12-14):
 * `boot/i18n.ts` must give vue-i18n a supported locale only.
 */

import { test, expect } from 'playwright/test';

import { supportedLocale } from '../../src/constant/languages';

test('a supported locale is kept', () => {
  expect(supportedLocale('fr-CH', 'en-US')).toBe('fr-CH');
});

for (const value of ['__proto__', 'constructor', 'de-CH', '', undefined, 42]) {
  test(`an unknown value gives the fallback: ${String(value)}`, () => {
    expect(supportedLocale(value, 'en-US')).toBe('en-US');
  });
}
