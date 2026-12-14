export const LOCALE_MAP = { en: 'en-US', fr: 'fr-CH' } as const;

// Type-safe key for LOCALE_MAP
export type Language = keyof typeof LOCALE_MAP;
export type Locale = (typeof LOCALE_MAP)[Language];
export const LANGUAGES = Object.keys(LOCALE_MAP) as Language[];

const LOCALES: readonly string[] = Object.values(LOCALE_MAP);

// The locale cookie is client input: an unknown value gives the fallback.
export const supportedLocale = (value: unknown, fallback: Locale): Locale => {
  let locale = fallback;
  if (typeof value === 'string' && LOCALES.includes(value)) {
    locale = value as Locale;
  }
  return locale;
};
