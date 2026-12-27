'use client';

import { useCallback, useEffect, useState } from 'react';
import toast from 'react-hot-toast';
import { serverMessage } from '@/lib/api';
import { emailApi, splitAddresses, type Frequency, type SavedSubscription, type Severity } from './emailApi';

const FIELD =
  'mt-1 w-full rounded-lg border border-gray-700 bg-gray-950 px-3 py-2 text-sm text-gray-100 focus:border-indigo-500 focus:outline-none disabled:opacity-60';
const LABEL = 'block text-sm text-gray-300';

/** Which alerts are emailed: to you, or to the organisation's shared mailbox. */
export function SubscriptionForm({ whose }: { whose: 'me' | 'shared' }) {
  const [saved, setSaved] = useState<SavedSubscription | null>(null);
  const [addresses, setAddresses] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const show = useCallback((value: SavedSubscription) => {
    setSaved(value);
    setAddresses(value.addresses.join(', '));
  }, []);

  useEffect(() => {
    let alive = true;
    emailApi
      .subscription(whose)
      .then((value) => alive && show(value))
      .catch((err) => alive && setError(serverMessage(err, 'Your email settings could not be loaded.')));
    return () => {
      alive = false;
    };
  }, [whose, show]);

  if (!saved) {
    return error ? (
      <p role="alert" className="text-sm text-red-300">
        {error}
      </p>
    ) : (
      <p className="text-sm text-gray-500">Loading…</p>
    );
  }

  const change = (part: Partial<SavedSubscription>) => setSaved({ ...saved, ...part });
  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const { min_severity, frequency, approvals } = saved;
      show(await emailApi.subscribe(whose, { min_severity, frequency, approvals, addresses: splitAddresses(addresses) }));
      toast.success('Saved');
    } catch (err) {
      setError(serverMessage(err, 'This could not be saved.'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={save} noValidate className="space-y-4">
      {!saved.ready && (
        <p className="rounded-lg border border-amber-800/60 bg-amber-950/30 px-3 py-2 text-sm text-amber-200">
          {whose === 'me'
            ? 'No mail server is set up yet, so nothing is sent. An administrator does that under Administration → Email.'
            : 'Set up the mail server first. Until then nothing is sent.'}
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <label className={LABEL}>
          Email alerts
          <select
            className={FIELD}
            value={saved.min_severity}
            onChange={(e) => change({ min_severity: e.target.value as Severity })}
          >
            <option value="off">None</option>
            <option value="critical">Critical only</option>
            <option value="high">High and critical</option>
            <option value="medium">Medium and above</option>
            <option value="low">Low and above</option>
          </select>
        </label>
        <label className={LABEL}>
          How often
          <select
            className={FIELD}
            value={saved.frequency}
            disabled={saved.min_severity === 'off'}
            onChange={(e) => change({ frequency: e.target.value as Frequency })}
          >
            <option value="immediate">Straight away (then at most every 10 minutes)</option>
            <option value="hourly">At most once an hour</option>
            <option value="daily">At most once a day</option>
          </select>
        </label>
      </div>
      <label className="flex items-start gap-2 text-sm text-gray-300">
        <input
          type="checkbox"
          className="mt-0.5"
          checked={saved.approvals}
          onChange={(e) => change({ approvals: e.target.checked })}
        />
        Also when a response action waits for approval
      </label>
      <label className={LABEL}>
        {whose === 'me' ? 'Send to' : 'Shared mailbox addresses'}
        <input
          className={FIELD}
          value={addresses}
          onChange={(e) => setAddresses(e.target.value)}
          placeholder={saved.account_address || 'soc@example.com, duty-officer@example.com'}
          spellCheck={false}
          autoCapitalize="off"
        />
        {whose === 'me' && (
          <span className="mt-1 block text-xs text-gray-500">Leave empty to use {saved.account_address}.</span>
        )}
      </label>
      {error && (
        <p role="alert" className="text-sm text-red-300">
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={saving}
        className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
      >
        {saving ? 'Saving…' : 'Save'}
      </button>
    </form>
  );
}
