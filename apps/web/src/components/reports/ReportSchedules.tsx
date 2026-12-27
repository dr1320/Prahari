'use client';

import { useCallback, useEffect, useState } from 'react';
import toast from 'react-hot-toast';
import { serverMessage } from '@/lib/api';
import { reportScheduleApi, splitAddresses, type ReportSchedule, type SentReport } from '@/components/settings/emailApi';

const DAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const FIELD =
  'mt-1 w-full rounded border border-gray-600 bg-gray-800 px-3 py-1.5 text-sm text-white focus:border-indigo-500 focus:outline-none';
const LABEL = 'block text-sm text-gray-300';

type Every = 'daily' | 'weekly' | 'monthly';

export function toCron(every: Every, weekday: number, time: string): string {
  const [hour, minute] = time.split(':').map(Number);
  if (every === 'daily') return `${minute} ${hour} * * *`;
  if (every === 'weekly') return `${minute} ${hour} * * ${weekday}`;
  return `${minute} ${hour} 1 * *`;
}

/** A schedule in words. One made elsewhere may only be readable as cron. */
export function describeCron(cron: string | null): string {
  const match = /^(\d+) (\d+) (\*|\d+) \* (\*|[0-6])$/.exec(cron ?? '');
  if (!match) return cron ?? 'Only when asked';
  const [, minute, hour, day, weekday] = match;
  const at = `at ${hour.padStart(2, '0')}:${minute.padStart(2, '0')}`;
  if (day !== '*' && weekday !== '*') return cron as string;
  if (day !== '*') return `Monthly on day ${day}, ${at}`;
  return weekday === '*' ? `Every day ${at}` : `Every ${DAYS[Number(weekday)]} ${at}`;
}

const OUTCOME: Record<SentReport['delivery_status'], string> = {
  sent: 'Sent',
  failed: 'Failed',
  skipped: 'Not sent',
  not_attempted: 'Not sent',
};

/** Reports that go out by email on their own. */
export function ReportSchedules() {
  const [schedules, setSchedules] = useState<ReportSchedule[] | null>(null);
  const [reports, setReports] = useState<SentReport[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [every, setEvery] = useState<Every>('weekly');
  const [weekday, setWeekday] = useState(1);
  const [time, setTime] = useState('09:00');
  const [recipients, setRecipients] = useState('');
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [list, sent] = await Promise.all([reportScheduleApi.list(), reportScheduleApi.sent()]);
      setSchedules(list);
      setReports(sent);
      setError(null);
    } catch (err) {
      setError(serverMessage(err, 'The scheduled reports could not be loaded.'));
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the first read, on arrival
    void load();
  }, [load]);

  const add = async (event: React.FormEvent) => {
    event.preventDefault();
    const to = splitAddresses(recipients);
    if (!to.length) {
      setFormError('Enter at least one address.');
      return;
    }
    setBusy('new');
    setFormError(null);
    try {
      await reportScheduleApi.create({
        name: { daily: 'Daily security report', weekly: 'Weekly security report', monthly: 'Monthly security report' }[every],
        report_type: { daily: 'custom', weekly: 'soc_weekly', monthly: 'executive_monthly' }[every],
        cron_schedule: toCron(every, weekday, time),
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
        recipients: to,
        output_format: 'pdf',
      });
      setAdding(false);
      setRecipients('');
      await load();
    } catch (err) {
      setFormError(serverMessage(err, 'The schedule could not be saved.'));
    } finally {
      setBusy(null);
    }
  };

  const sendNow = async (id: string) => {
    setBusy(id);
    try {
      const report = await reportScheduleApi.sendNow(id);
      if (report.delivery_status === 'sent') toast.success('Report sent');
      else toast.error(report.delivery_detail || 'The report was not sent.');
      await load();
    } catch (err) {
      toast.error(serverMessage(err, 'The report could not be sent.'));
    } finally {
      setBusy(null);
    }
  };

  const remove = async (schedule: ReportSchedule) => {
    if (!window.confirm(`Stop sending "${schedule.name}"?`)) return;
    try {
      await reportScheduleApi.remove(schedule.id);
      await load();
    } catch (err) {
      toast.error(serverMessage(err, 'The schedule could not be removed.'));
    }
  };

  return (
    <section className="space-y-4 rounded-xl border border-gray-700 bg-gray-900 p-5" aria-label="Email this report">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">Email this report</h2>
          <p className="mt-0.5 text-sm text-gray-400">Sent as a PDF, on a schedule, to anybody you choose.</p>
        </div>
        {!adding && (
          <button
            type="button"
            onClick={() => setAdding(true)}
            className="rounded border border-gray-600 bg-gray-800 px-3 py-1.5 text-sm text-gray-200 hover:bg-gray-700"
          >
            Add schedule
          </button>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-300">
          {error}
        </p>
      )}
      {schedules?.length === 0 && !adding && !error && <p className="text-sm text-gray-500">No reports are scheduled.</p>}

      {schedules && schedules.length > 0 && (
        <ul className="divide-y divide-gray-800">
          {schedules.map((s) => {
            const last = reports.find((r) => r.template_id === s.id);
            return (
              <li key={s.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
                <div className="min-w-0 flex-1">
                  <p className="font-medium text-gray-100">{s.name}</p>
                  <p className="text-gray-400">
                    {describeCron(s.cron_schedule)} ({s.timezone}) · {(s.recipients ?? []).join(', ') || 'no recipients'}
                  </p>
                  {last && (
                    <p className={last.delivery_status === 'sent' ? 'text-gray-500' : 'text-amber-300'}>
                      {OUTCOME[last.delivery_status]} {new Date(last.created_at).toLocaleString()}
                      {last.delivery_status !== 'sent' && last.delivery_detail ? `: ${last.delivery_detail}` : ''}
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => sendNow(s.id)}
                  className="rounded border border-gray-600 px-3 py-1.5 text-gray-200 hover:bg-gray-800 disabled:opacity-50"
                >
                  {busy === s.id ? 'Sending…' : 'Send now'}
                </button>
                <button
                  type="button"
                  onClick={() => remove(s)}
                  className="rounded px-2 py-1.5 text-red-300 hover:bg-red-950/40"
                  aria-label={`Remove ${s.name}`}
                >
                  Remove
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {adding && (
        <form onSubmit={add} noValidate className="space-y-4 border-t border-gray-800 pt-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <label className={LABEL}>
              How often
              <select className={FIELD} value={every} onChange={(e) => setEvery(e.target.value as Every)}>
                <option value="daily">Every day</option>
                <option value="weekly">Every week</option>
                <option value="monthly">Every month, on the 1st</option>
              </select>
            </label>
            {every === 'weekly' && (
              <label className={LABEL}>
                Day
                <select className={FIELD} value={weekday} onChange={(e) => setWeekday(Number(e.target.value))}>
                  {DAYS.map((day, n) => (
                    <option key={day} value={n}>
                      {day}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className={LABEL}>
              Time (your time zone)
              <input type="time" className={FIELD} value={time} required onChange={(e) => setTime(e.target.value || '09:00')} />
            </label>
          </div>
          <label className={LABEL}>
            Send to
            <input
              className={FIELD}
              value={recipients}
              onChange={(e) => setRecipients(e.target.value)}
              placeholder="ciso@example.com, board@example.com"
              spellCheck={false}
              autoCapitalize="off"
            />
          </label>
          {formError && (
            <p role="alert" className="text-sm text-red-300">
              {formError}
            </p>
          )}
          <div className="flex gap-3">
            <button
              type="submit"
              disabled={busy !== null}
              className="rounded bg-violet-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50"
            >
              Save schedule
            </button>
            <button type="button" onClick={() => setAdding(false)} className="px-2 text-sm text-gray-400 hover:text-gray-200">
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
