'use client';

import { useState } from 'react';
import { authApi, serverMessage } from '@/lib/api';
import { NewPasswordFields, newPasswordProblem } from '@/components/settings/NewPasswordFields';

/** Your own password. Everybody has this page; the server refuses accounts
 *  that sign in with single sign-on. */
export function ChangePasswordView() {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [repeat, setRepeat] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const problem = newPasswordProblem(next, repeat);
    if (problem) {
      setError(problem);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await authApi.changePassword(current, next);
      await authApi.logout();
      window.location.assign('/login');
    } catch (err) {
      setError(serverMessage(err, 'The password could not be changed.'));
      setSaving(false);
    }
  };

  return (
    <form onSubmit={submit} className="max-w-md space-y-4 rounded-xl border border-gray-800 bg-gray-900/40 p-5" noValidate>
      <header>
        <h2 className="text-base font-semibold text-gray-100">Change password</h2>
        <p className="mt-1 text-sm text-gray-400">
          You will be signed out everywhere, this browser included, and sign in again with the new password.
        </p>
      </header>
      <label className="block">
        <span className="mb-1.5 block text-sm font-medium text-fg-secondary">Current password</span>
        <input
          type="password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
          disabled={saving}
          required
          className="w-full rounded border border-gray-700 bg-surface-card px-3.5 py-2.5 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none"
        />
      </label>
      <NewPasswordFields next={next} repeat={repeat} onNext={setNext} onRepeat={setRepeat} disabled={saving} />
      {error && (
        <p role="alert" className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2.5 text-xs text-red-300">
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={saving || !current || !next || !repeat}
        className="rounded bg-accent px-4 py-2.5 text-sm font-semibold text-[#0b2d5b] transition hover:brightness-95 disabled:bg-gray-800 disabled:text-gray-500"
      >
        {saving ? 'Changing…' : 'Change password'}
      </button>
    </form>
  );
}
