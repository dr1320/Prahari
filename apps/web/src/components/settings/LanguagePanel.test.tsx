/**
 * The language switcher, and the honesty of what it claims to translate.
 *
 * Issue #1729. The switcher is the easy half; the hard half is that the
 * catalogue covers the analyst surfaces and not the console, so a switcher
 * that silently translates a sliver reads as *more* broken than a page that
 * was never translated. What is asserted here is therefore as much about
 * the disclosure as about the control:
 *
 * * **switching works end to end** — picking a language changes the strings
 *   and the document's reading direction;
 * * **languages are offered under their own names** — somebody looking for
 *   Arabic scans for العربية, not for the English word;
 * * **the scope table tells the truth per surface** — translated, falling
 *   back, or not covered at all, each derived from the catalogue rather
 *   than from a sentence that goes stale the first time a surface is
 *   added. A surface the catalogue has never heard of must read "not
 *   translated" and never 100%, because zero of zero is not full coverage;
 * * **the counts are catalogue strings, not a share of the console** — the
 *   note that says so has to be on screen, or "46 of 52" reads as "most of
 *   the product is in Arabic", which is wildly untrue.
 */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const currentUser = vi.hoisted(() => vi.fn<() => unknown>(() => null));
const updateUserPreferences = vi.hoisted(() =>
  vi.fn<(p: Record<string, unknown>) => Promise<unknown>>(() => Promise.resolve({})),
);

vi.mock('@/lib/api', () => ({
  __esModule: true,
  authApi: { currentUser, updateUserPreferences },
}));

import { LanguagePanel } from './LanguagePanel';
import { LocaleProvider } from '@/components/i18n/LocaleProvider';
import { en } from '@/lib/i18n/messages/en';
import { hi } from '@/lib/i18n/messages/hi';

function renderPanel() {
  return render(
    <LocaleProvider>
      <LanguagePanel />
    </LocaleProvider>,
  );
}

/** The scope row for a destination, found by its visible label. */
function scopeRow(label: string): HTMLElement {
  const row = screen.getByText(label).closest('li');
  if (!row) throw new Error(`no scope row for ${label}`);
  return row;
}

beforeEach(() => {
  window.localStorage.clear();
  currentUser.mockReturnValue(null);
  document.documentElement.setAttribute('dir', 'ltr');
});

afterEach(() => {
  vi.clearAllMocks();
});

describe('LanguagePanel', () => {
  it('offers each language under its own name', () => {
    renderPanel();

    expect(screen.getByRole('button', { name: /English/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /हिन्दी/ })).toBeTruthy();
  });

  it('switches the console to Hindi', async () => {
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole('button', { name: /हिन्दी/ }));

    expect(document.documentElement.getAttribute('dir')).toBe('ltr');
    expect(document.documentElement.getAttribute('lang')).toBe('hi');
    expect(screen.getByText('यह क्या अनुवाद करता है')).toBeTruthy();
    expect(screen.queryByText(en.language.scopeTitle)).toBeNull();
  });

  it('marks the pressed language, so the current choice is visible', async () => {
    const user = userEvent.setup();
    renderPanel();

    expect(screen.getByRole('button', { name: /English/ }).getAttribute('aria-pressed')).toBe('true');

    await user.click(screen.getByRole('button', { name: /हिन्दी/ }));

    expect(screen.getByRole('button', { name: /हिन्दी/ }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('button', { name: /English/ }).getAttribute('aria-pressed')).toBe('false');
  });

  it('states the scope rather than leaving the reader to discover it', () => {
    renderPanel();

    expect(screen.getByText(en.language.scopeNote)).toBeTruthy();
    expect(screen.getByText(en.language.contribute)).toBeTruthy();
  });

  it('reports a covered surface as translated', async () => {
    const user = userEvent.setup();
    renderPanel();
    await user.click(screen.getByRole('button', { name: /हिन्दी/ }));

    expect(within(scopeRow('अलर्ट')).getByText('अनुवादित')).toBeTruthy();
  });

  it('reports a surface the locale leaves untranslated as falling back', async () => {
    const user = userEvent.setup();
    renderPanel();
    await user.click(screen.getByRole('button', { name: /हिन्दी/ }));

    expect(within(scopeRow('सेटिंग्स')).getByText('अंग्रेजी में दिखता है')).toBeTruthy();
  });

  it('reports a surface with no keys as not translated, never as complete', () => {
    renderPanel();

    const row = scopeRow('Explore');
    expect(within(row).getByText(en.language.absent)).toBeTruthy();
    expect(within(row).queryByText(/of \d+ strings/)).toBeNull();
  });

  it('counts the strings the catalogues actually carry', () => {
    const flatten = (node: unknown, prefix = ''): string[] =>
      typeof node === 'object' && node !== null
        ? Object.entries(node).flatMap(([k, v]) =>
            typeof v === 'string' ? [prefix ? `${prefix}.${k}` : k] : flatten(v, prefix ? `${prefix}.${k}` : k),
          )
        : [];

    const total = flatten(en).length;
    const translated = flatten(hi).length;
    expect(total).toBeGreaterThan(translated);

    renderPanel();

    const hindi = screen.getByRole('button', { name: /हिन्दी/ });
    expect(within(hindi).getByText(`${translated} of ${total} strings`)).toBeTruthy();
  });
});
