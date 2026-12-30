'use client';

/**
 * Shift handoffs, from real rows.
 *
 * This view used to render fabricated domain data unconditionally and made
 * no API call; then it rendered an honest "not yet wired" state. The
 * backend now exists (`/api/v1/operating-model/*`): shifts are tenant
 * configuration, and a handoff is a SNAPSHOT of the tenant's real open
 * work generated at shift end — open alerts by severity, attention cases,
 * pending approvals, running investigations — acknowledged by the shift
 * coming on. Nothing here is invented: an empty tenant shows an empty
 * state, an unreachable API shows the error, and a snapshot section whose
 * store could not answer renders its `could_not_check` reason.
 */

import { useCallback, useEffect, useState } from 'react';
import { clsx } from 'clsx';
import toast from 'react-hot-toast';
import { EmptyState, EmptyStateIcons } from '@/components/ui/EmptyState';
import { Skeleton } from '@/components/ui/Skeleton';
import { apiFetch } from '@/lib/api';

interface Shift {
  id: string;
  name: string;
  timezone: string;
  start_minute: number;
  end_minute: number;
  weekdays: number[];
  enabled: boolean;
}

interface AttentionCase {
  case_number?: string;
  title?: string;
  severity?: string;
  unowned?: boolean;
  overdue?: boolean;
  could_not_check?: string;
}

interface Snapshot {
  window?: { start: string; end: string };
  open_alerts_by_severity?: Record<string, number | string>;
  attention_cases?: AttentionCase[];
  pending_approvals?: number | { could_not_check: string };
  running_investigations?: number | { could_not_check: string };
  this_shift?: { alerts_in?: number; alerts_closed?: number; could_not_check?: string; note?: string };
}

interface Handoff {
  id: string;
  shift_id: string;
  window_start: string;
  window_end: string;
  snapshot: Snapshot;
  notes: string;
  acked_by: string | null;
  acked_at: string | null;
}

const SEVERITY_ORDER = ['critical', 'high', 'medium', 'low', 'info'];

const SEVERITY_CLASS: Record<string, string> = {
  critical: 'sev-critical',
  high: 'sev-high',
  medium: 'sev-medium',
  low: 'sev-low',
  info: 'text-slate-400 bg-slate-500/10 border-slate-500/20',
};

const WEEKDAYS: { iso: number; label: string }[] = [
  { iso: 1, label: 'Mon' },
  { iso: 2, label: 'Tue' },
  { iso: 3, label: 'Wed' },
  { iso: 4, label: 'Thu' },
  { iso: 5, label: 'Fri' },
  { iso: 6, label: 'Sat' },
  { iso: 7, label: 'Sun' },
];

const COMMON_TIMEZONES = [
  'Asia/Kolkata',
  'UTC',
  'America/New_York',
  'America/Chicago',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Berlin',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Australia/Sydney',
];

function minuteLabel(minute: number): string {
  const h = String(Math.floor(minute / 60)).padStart(2, '0');
  const m = String(minute % 60).padStart(2, '0');
  return `${h}:${m}`;
}

function timeToMinute(value: string): number | null {
  const match = /^(\d{2}):(\d{2})$/.exec(value.trim());
  if (!match) return null;
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (hours < 0 || hours > 23 || minutes < 0 || minutes > 59) return null;
  return hours * 60 + minutes;
}

function weekdaysLabel(days: number[]): string {
  const unique = Array.from(new Set(days)).sort((a, b) => a - b);
  if (unique.length === 7) return 'Daily';
  if (unique.length === 5 && unique.every((d, i) => d === i + 1)) return 'Mon–Fri';
  return unique
    .map((d) => WEEKDAYS.find((w) => w.iso === d)?.label ?? String(d))
    .join(', ');
}

function defaultTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}

interface ShiftFormProps {
  initial: Shift | null;
  saving: boolean;
  error: string | null;
  onCancel: () => void;
  onSubmit: (payload: {
    name: string;
    timezone: string;
    start_minute: number;
    end_minute: number;
    weekdays: number[];
    enabled: boolean;
  }) => Promise<void>;
}

function ShiftForm({ initial, saving, error, onCancel, onSubmit }: ShiftFormProps) {
  const [name, setName] = useState(initial?.name ?? '');
  const [timezone, setTimezone] = useState(initial?.timezone ?? defaultTimezone());
  const [startTime, setStartTime] = useState(minuteLabel(initial?.start_minute ?? 480));
  const [endTime, setEndTime] = useState(minuteLabel(initial?.end_minute ?? 960));
  const [weekdays, setWeekdays] = useState<number[]>(
    initial?.weekdays?.length ? [...initial.weekdays].sort((a, b) => a - b) : [1, 2, 3, 4, 5, 6, 7],
  );
  const [enabled, setEnabled] = useState(initial?.enabled ?? true);
  const [localError, setLocalError] = useState<string | null>(null);

  const toggleDay = (iso: number) => {
    setWeekdays((prev) =>
      prev.includes(iso) ? prev.filter((d) => d !== iso) : [...prev, iso].sort((a, b) => a - b),
    );
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setLocalError(null);
    const trimmedName = name.trim();
    const trimmedTz = timezone.trim();
    const startMinute = timeToMinute(startTime);
    const endMinute = timeToMinute(endTime);
    if (!trimmedName) {
      setLocalError('Enter a shift name.');
      return;
    }
    if (!trimmedTz) {
      setLocalError('Enter an IANA timezone (for example, Asia/Kolkata or UTC).');
      return;
    }
    if (startMinute === null || endMinute === null) {
      setLocalError('Enter valid start and end times (HH:MM).');
      return;
    }
    if (startMinute === endMinute) {
      setLocalError('The shift starts and ends at the same time. For a whole day, use 00:00 to 23:59.');
      return;
    }
    if (weekdays.length === 0) {
      setLocalError('Select at least one weekday.');
      return;
    }
    await onSubmit({
      name: trimmedName,
      timezone: trimmedTz,
      start_minute: startMinute,
      end_minute: endMinute,
      weekdays,
      enabled,
    });
  };

  const shownError = localError ?? error;

  return (
    <form
      onSubmit={(event) => void handleSubmit(event)}
      className="rounded-lg border border-slate-700 bg-slate-900/80 p-4 space-y-4"
      aria-label={initial ? 'Edit shift' : 'Create shift'}
    >
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-100">
          {initial ? `Edit shift: ${initial.name}` : 'New shift'}
        </h3>
        <button
          type="button"
          onClick={onCancel}
          className="text-xs text-slate-400 hover:text-slate-200"
        >
          Cancel
        </button>
      </div>

      <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
        <div>
          <label htmlFor="shift-name" className="block text-xs font-medium text-slate-300">
            Shift name
          </label>
          <input
            id="shift-name"
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={120}
            required
            placeholder="Day Shift"
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>

        <div>
          <label htmlFor="shift-timezone" className="block text-xs font-medium text-slate-300">
            Timezone
          </label>
          <input
            id="shift-timezone"
            type="text"
            list="shift-timezone-options"
            value={timezone}
            onChange={(event) => setTimezone(event.target.value)}
            required
            placeholder="Asia/Kolkata"
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
          <datalist id="shift-timezone-options">
            {COMMON_TIMEZONES.map((tz) => (
              <option key={tz} value={tz} />
            ))}
          </datalist>
        </div>

        <div>
          <label htmlFor="shift-start" className="block text-xs font-medium text-slate-300">
            Start time
          </label>
          <input
            id="shift-start"
            type="time"
            value={startTime}
            onChange={(event) => setStartTime(event.target.value)}
            required
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>

        <div>
          <label htmlFor="shift-end" className="block text-xs font-medium text-slate-300">
            End time
          </label>
          <input
            id="shift-end"
            type="time"
            value={endTime}
            onChange={(event) => setEndTime(event.target.value)}
            required
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <span className="block text-xs font-medium text-slate-300">Active days</span>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {WEEKDAYS.map((day) => {
              const active = weekdays.includes(day.iso);
              return (
                <button
                  key={day.iso}
                  type="button"
                  onClick={() => toggleDay(day.iso)}
                  aria-pressed={active}
                  className={clsx(
                    'rounded border px-2.5 py-1 text-xs font-medium transition-colors',
                    active
                      ? 'border-emerald-500/60 bg-emerald-500/15 text-emerald-300'
                      : 'border-slate-700 bg-slate-950 text-slate-400 hover:text-slate-200',
                  )}
                >
                  {day.label}
                </button>
              );
            })}
          </div>
        </div>

        <label className="inline-flex items-center gap-2 text-sm text-slate-300">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
            className="rounded border-slate-600 bg-slate-950"
          />
          Enabled
        </label>
      </div>

      {shownError && (
        <p role="alert" className="text-xs text-red-400">
          {shownError}
        </p>
      )}

      <div className="flex items-center gap-2">
        <button
          type="submit"
          disabled={saving}
          className="rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
        >
          {saving ? 'Saving…' : initial ? 'Save changes' : 'Create shift'}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={saving}
          className="rounded-md border border-slate-700 px-3 py-1.5 text-sm text-slate-300 hover:bg-slate-800 disabled:opacity-50"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}

export function ShiftsView() {
  const [shifts, setShifts] = useState<Shift[]>([]);
  const [handoffs, setHandoffs] = useState<Handoff[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notesDraft, setNotesDraft] = useState<Record<string, string>>({});
  const [formOpen, setFormOpen] = useState(false);
  const [editingShift, setEditingShift] = useState<Shift | null>(null);
  const [savingShift, setSavingShift] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [shiftsResp, handoffsResp] = await Promise.all([
        apiFetch('/api/v1/operating-model/shifts'),
        apiFetch('/api/v1/operating-model/handoffs'),
      ]);
      if (!shiftsResp.ok || !handoffsResp.ok) {
        throw new Error(`shifts ${shiftsResp.status}, handoffs ${handoffsResp.status}`);
      }
      setShifts(await shiftsResp.json());
      setHandoffs(await handoffsResp.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : 'request failed');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const generateNow = async () => {
    try {
      const resp = await apiFetch('/api/v1/operating-model/handoffs/generate', { method: 'POST' });
      if (!resp.ok) throw new Error(`generate ${resp.status}`);
      setHandoffs(await resp.json());
      toast.success('Due handoffs generated');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'generation failed');
    }
  };

  const ack = async (handoffId: string) => {
    try {
      const resp = await apiFetch(`/api/v1/operating-model/handoffs/${handoffId}/ack`, { method: 'POST' });
      if (!resp.ok) throw new Error(`ack ${resp.status}`);
      const updated: Handoff = await resp.json();
      setHandoffs((prev) => prev.map((h) => (h.id === updated.id ? updated : h)));
      toast.success('Handoff acknowledged');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'ack failed');
    }
  };

  const saveNotes = async (handoffId: string) => {
    try {
      const resp = await apiFetch(`/api/v1/operating-model/handoffs/${handoffId}/notes`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ notes: notesDraft[handoffId] ?? '' }),
      });
      if (!resp.ok) throw new Error(`notes ${resp.status}`);
      const updated: Handoff = await resp.json();
      setHandoffs((prev) => prev.map((h) => (h.id === updated.id ? updated : h)));
      toast.success('Notes saved');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'saving notes failed');
    }
  };

  const openCreate = () => {
    setFormError(null);
    setEditingShift(null);
    setFormOpen(true);
  };

  const openEdit = (shift: Shift) => {
    setFormError(null);
    setEditingShift(shift);
    setFormOpen(true);
  };

  const closeForm = () => {
    setFormOpen(false);
    setEditingShift(null);
    setFormError(null);
  };

  const saveShift = async (payload: {
    name: string;
    timezone: string;
    start_minute: number;
    end_minute: number;
    weekdays: number[];
    enabled: boolean;
  }) => {
    setSavingShift(true);
    setFormError(null);
    try {
      const url = editingShift
        ? `/api/v1/operating-model/shifts/${editingShift.id}`
        : '/api/v1/operating-model/shifts';
      const resp = await apiFetch(url, {
        method: editingShift ? 'PATCH' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!resp.ok) {
        let detail = `HTTP ${resp.status}`;
        try {
          const body = (await resp.json()) as { detail?: string };
          if (typeof body?.detail === 'string' && body.detail.trim()) {
            detail = body.detail;
          }
        } catch {
          // Keep status code fallback when response has no JSON body.
        }
        throw new Error(detail);
      }
      const saved: Shift = await resp.json();
      setShifts((prev) =>
        (editingShift ? prev.map((s) => (s.id === saved.id ? saved : s)) : [...prev, saved]).sort((a, b) =>
          a.name.localeCompare(b.name),
        ),
      );
      toast.success(editingShift ? 'Shift updated' : 'Shift created');
      closeForm();
    } catch (err) {
      const message = err instanceof Error ? err.message : 'saving shift failed';
      setFormError(message);
      toast.error(message);
    } finally {
      setSavingShift(false);
    }
  };

  if (loading) {
    // Skeleton-first loading (UI program Phase 2): the shape of the page,
    // not a sentence about it.
    return (
      <div className="space-y-4 p-2" aria-busy="true">
        <span className="sr-only">Loading shift handoffs…</span>
        <Skeleton className="h-6 w-56" />
        <Skeleton className="h-28 w-full rounded-xl" />
        <Skeleton className="h-28 w-full rounded-xl" />
        <Skeleton className="h-28 w-2/3 rounded-xl" />
      </div>
    );
  }

  if (error) {
    return (
      <EmptyState
        icon={EmptyStateIcons.alert}
        title="Shift board unavailable"
        description={`The operating-model API could not be reached: ${error}. Nothing is shown rather than something invented.`}
      />
    );
  }

  if (shifts.length === 0) {
    return (
      <div className="space-y-6">
        {formOpen ? (
          <ShiftForm
            key="new"
            initial={null}
            saving={savingShift}
            error={formError}
            onCancel={closeForm}
            onSubmit={saveShift}
          />
        ) : (
          <EmptyState
            icon={EmptyStateIcons.case}
            title="No shifts defined"
            description="Define your SOC shifts (name, timezone, hours, and active days) below. Handoffs are generated from your real open work at each shift end — nothing is invented."
            action={
              <button
                type="button"
                onClick={openCreate}
                className="rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500"
              >
                Add shift
              </button>
            }
          />
        )}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold text-slate-100">Shift handoffs</h2>
          <p className="text-sm text-slate-400">
            Snapshots of real open work at each shift end. Sections that could not be measured say so.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={openCreate}
            className="rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500"
          >
            New shift
          </button>
          <button
            type="button"
            onClick={generateNow}
            className="rounded-md border border-slate-700 bg-surface-card px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-700"
          >
            Generate due handoffs
          </button>
        </div>
      </div>

      {formOpen && (
        <ShiftForm
          key={editingShift?.id ?? 'new'}
          initial={editingShift}
          saving={savingShift}
          error={formError}
          onCancel={closeForm}
          onSubmit={saveShift}
        />
      )}

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {shifts.map((shift) => (
          <div key={shift.id} className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-slate-100">{shift.name}</span>
              <div className="flex items-center gap-2">
                <span
                  className={clsx(
                    'rounded px-2 py-0.5 text-xs',
                    shift.enabled ? 'bg-emerald-500/10 text-emerald-400' : 'bg-slate-600/20 text-slate-400',
                  )}
                >
                  {shift.enabled ? 'enabled' : 'disabled'}
                </span>
                <button
                  type="button"
                  onClick={() => openEdit(shift)}
                  className="rounded border border-slate-700 px-2 py-0.5 text-xs text-slate-300 hover:bg-slate-800"
                >
                  Edit
                </button>
              </div>
            </div>
            <p className="mt-1 text-sm text-slate-400">
              {minuteLabel(shift.start_minute)}–{minuteLabel(shift.end_minute)} · {shift.timezone}
            </p>
            <p className="mt-0.5 text-xs text-slate-500">{weekdaysLabel(shift.weekdays)}</p>
          </div>
        ))}
      </div>

      {handoffs.length === 0 ? (
        <EmptyState
          icon={EmptyStateIcons.search}
          title="No handoffs yet"
          description="A handoff appears when a shift occurrence ends (the sweep runs every few minutes), or generate due handoffs now."
        />
      ) : (
        <div className="space-y-4">
          {handoffs.map((handoff) => {
            const snapshot = handoff.snapshot ?? {};
            const severities = snapshot.open_alerts_by_severity ?? {};
            return (
              <div key={handoff.id} className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm text-slate-300">
                    <span className="font-medium text-slate-100">
                      {new Date(handoff.window_start).toLocaleString()} → {new Date(handoff.window_end).toLocaleString()}
                    </span>
                  </div>
                  {handoff.acked_at ? (
                    <span className="rounded bg-emerald-500/10 px-2 py-0.5 text-xs text-emerald-400">
                      acknowledged {new Date(handoff.acked_at).toLocaleString()}
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => void ack(handoff.id)}
                      className="rounded-md bg-emerald-600 px-3 py-1 text-sm text-white hover:bg-emerald-500"
                    >
                      Acknowledge handoff
                    </button>
                  )}
                </div>

                <div className="mt-3 flex flex-wrap gap-2">
                  {SEVERITY_ORDER.map((sev) => {
                    const count = severities[sev];
                    if (count === undefined) return null;
                    return (
                      <span
                        key={sev}
                        className={clsx('rounded border px-2 py-0.5 text-xs', SEVERITY_CLASS[sev])}
                      >
                        {sev}: {String(count)} open
                      </span>
                    );
                  })}
                  {'could_not_check' in severities && (
                    <span className="rounded border border-slate-600 px-2 py-0.5 text-xs text-slate-400">
                      open alerts: could not check ({String(severities.could_not_check)})
                    </span>
                  )}
                  <span className="rounded border border-slate-700 px-2 py-0.5 text-xs text-slate-300">
                    pending approvals: {typeof snapshot.pending_approvals === 'number' ? snapshot.pending_approvals : 'could not check'}
                  </span>
                  <span className="rounded border border-slate-700 px-2 py-0.5 text-xs text-slate-300">
                    running investigations: {typeof snapshot.running_investigations === 'number' ? snapshot.running_investigations : 'could not check'}
                  </span>
                </div>

                {(snapshot.attention_cases?.length ?? 0) > 0 && (
                  <div className="mt-3">
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                      Needs attention ({snapshot.attention_cases!.length})
                    </h4>
                    <ul className="mt-1 space-y-1">
                      {snapshot.attention_cases!.slice(0, 8).map((item, index) => (
                        <li key={item.case_number ?? index} className="text-sm text-slate-300">
                          {item.could_not_check ? (
                            <span className="text-slate-400">could not check ({item.could_not_check})</span>
                          ) : (
                            <>
                              <span className="font-mono text-slate-200">{item.case_number}</span> {item.title}
                              {item.unowned && <span className="ml-2 text-xs text-orange-400">unowned</span>}
                              {item.overdue && <span className="ml-2 text-xs text-red-400">overdue</span>}
                            </>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="mt-3">
                  <label className="text-xs font-semibold uppercase tracking-wide text-slate-400" htmlFor={`notes-${handoff.id}`}>
                    Outgoing notes
                  </label>
                  <textarea
                    id={`notes-${handoff.id}`}
                    defaultValue={handoff.notes}
                    onChange={(event) => setNotesDraft((prev) => ({ ...prev, [handoff.id]: event.target.value }))}
                    rows={2}
                    className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200"
                    placeholder="What the next shift needs to know — the one human-authored field."
                  />
                  <button
                    type="button"
                    onClick={() => void saveNotes(handoff.id)}
                    className="mt-1 rounded-md border border-slate-700 px-3 py-1 text-xs text-slate-300 hover:bg-slate-800"
                  >
                    Save notes
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default ShiftsView;
