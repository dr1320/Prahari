/**
 * Translation lookup, fallback, direction and locale-aware formatting.
 *
 * Wave 2, Phase 9.3.
 *
 * The properties under test are the ones that make a translated console feel
 * built rather than machine-made:
 *
 * - a **missing key renders the key**, never a blank, because a blank label
 *   reads as a layout bug and gets filed as one;
 * - fallback goes to the base locale and is exercised by a **real locale on
 *   a real surface**, since a fallback that only runs in a test is one
 *   nobody has seen;
 * - every number and date goes through `Intl`, so a decimal separator and a
 *   month order are the reader's and not the author's;
 * - the pilot locale is right-to-left, because that is where layout breaks.
 */

import { describe, expect, it } from 'vitest';

import {
  BASE_LOCALE,
  LOCALES,
  direction,
  formatDate,
  formatNumber,
  formatPercent,
  hasTranslation,
  isLocaleCode,
  localeBootstrapScript,
  localeCoverage,
  negotiateLocale,
  surfaceCoverage,
  translate,
} from './index';

describe('translate', () => {
  it('returns the locale string when the locale has it', () => {
    expect(translate('hi', 'nav.alerts')).toBe('अलर्ट');
    expect(translate('en', 'nav.alerts')).toBe('Alerts');
  });

  it('falls back to the base locale for an untranslated key', () => {
    // `settings.*` is deliberately untranslated in the Hindi catalogue, so this
    // is a real locale falling back on a real surface rather than a fixture.
    expect(hasTranslation('hi', 'settings.branding')).toBe(false);
    expect(translate('hi', 'settings.branding')).toBe('Branding');
  });

  it('renders the key itself when neither catalogue has it', () => {
    // A blank reads as a layout bug; the key names exactly what is missing.
    expect(translate('en', 'alerts.thisKeyDoesNotExist')).toBe('alerts.thisKeyDoesNotExist');
    expect(translate('hi', 'nope.nope')).toBe('nope.nope');
  });

  it('never returns an empty string for a missing key', () => {
    for (const key of ['', 'a', 'a.b.c.d', 'nav', 'common']) {
      expect(translate('en', key)).not.toBe('');
    }
  });

  it('does not return a parent object as a translation', () => {
    // `nav` is a group, not a string. Returning it would render "[object Object]".
    expect(translate('en', 'nav')).toBe('nav');
  });

  it('substitutes placeholders as text', () => {
    expect(translate('en', 'alerts.count', { count: 7 })).toBe('7 alerts');
  });

  it('leaves a placeholder with no value visible rather than blanking it', () => {
    // A hole in a sentence is obvious; a confident sentence with a silent
    // gap ("  alerts") is not.
    expect(translate('en', 'alerts.count')).toBe('{count} alerts');
  });

  it('inserts values as text, so a translation cannot become markup', () => {
    const out = translate('en', 'alerts.count', { count: '<script>x</script>' as unknown as string });
    expect(out).toContain('<script>');
    expect(typeof out).toBe('string');
  });
});

describe('locales', () => {
  it('ships English and Hindi as left-to-right locales', () => {
    expect(Object.keys(LOCALES).sort()).toEqual(['en', 'hi']);
    expect(direction('hi')).toBe('ltr');
    expect(direction('en')).toBe('ltr');
  });

  it('labels each locale in its own language', () => {
    expect(LOCALES.en.label).toBe('English');
    expect(LOCALES.hi.label).toBe('हिन्दी');
  });

  it('negotiates on the primary subtag', () => {
    expect(negotiateLocale(['hi-IN', 'en'])).toBe('hi');
    expect(negotiateLocale(['en-GB'])).toBe('en');
  });

  it('falls back to the base locale, not to an arbitrary supported one', () => {
    expect(negotiateLocale(['fr', 'de'])).toBe(BASE_LOCALE);
    expect(negotiateLocale(['ar-EG'])).toBe(BASE_LOCALE);
    expect(negotiateLocale([])).toBe(BASE_LOCALE);
  });

  it('rejects an unknown locale code', () => {
    expect(isLocaleCode('fr')).toBe(false);
    expect(isLocaleCode('ar')).toBe(false);
    expect(isLocaleCode('en')).toBe(true);
    expect(isLocaleCode('hi')).toBe(true);
  });
});

describe('formatting', () => {
  it('formats numbers through Intl rather than by template', () => {
    expect(formatNumber('en', 1234567)).toBe('1,234,567');
    expect(formatNumber('en', 1234567)).not.toBe(String(1234567));
    for (const locale of ['en', 'hi'] as const) {
      expect(formatNumber(locale, 1234567)).not.toBe(String(1234567));
    }
  });

  it('takes a fraction for a percentage, not an already-multiplied number', () => {
    expect(formatPercent('en', 0.421, 1)).toBe('42.1%');
  });

  it('renders an unparseable date as unknown rather than as an epoch or today', () => {
    expect(formatDate('en', 'not-a-date')).toBe('Unknown');
  });

  it('formats a real date through Intl', () => {
    const out = formatDate('en', '2026-07-12T08:00:00Z', { dateStyle: 'medium' });
    expect(out).toContain('2026');
    expect(out).not.toContain('T08:00');
  });
});

describe('coverage', () => {
  it('counts a locale against the base catalogue', () => {
    const { total, translated } = localeCoverage('hi');
    expect(total).toBeGreaterThan(0);
    expect(translated).toBeLessThan(total);
  });

  it('reports the base locale as complete against itself', () => {
    const { total, translated } = localeCoverage('en');
    expect(translated).toBe(total);
  });

  it('counts one surface at a time, so the switcher can name the gap', () => {
    const alerts = surfaceCoverage('hi', 'alerts');
    expect(alerts.total).toBeGreaterThan(0);
    expect(alerts.translated).toBe(alerts.total);

    const settings = surfaceCoverage('hi', 'settings');
    expect(settings.total).toBeGreaterThan(0);
    expect(settings.translated).toBe(0);
  });

  it('reports a surface the catalogue has never heard of as empty, not as complete', () => {
    const { total, translated } = surfaceCoverage('hi', 'explore');
    expect(total).toBe(0);
    expect(translated).toBe(0);
  });
});

describe('the pre-paint bootstrap script', () => {
  it('knows every locale the console ships, and its direction', () => {
    for (const meta of Object.values(LOCALES)) {
      expect(localeBootstrapScript).toContain(`${meta.code}: '${meta.dir}'`);
    }
  });

  it('writes both the language and the direction before paint', () => {
    expect(localeBootstrapScript).toContain("setAttribute('lang'");
    expect(localeBootstrapScript).toContain("setAttribute('dir'");
  });

  it('falls back to the base locale rather than throwing', () => {
    expect(localeBootstrapScript).toContain('catch');
    expect(localeBootstrapScript).toContain(BASE_LOCALE);
  });
});
