'use client';

import { useState } from 'react';
import toast from 'react-hot-toast';
import { adminUsersApi, serverMessage, type AdminUserRow, type RbacRole, type TemporaryPassword } from '@/lib/api';

const FIELD =
  'mt-1 w-full rounded-lg border border-gray-700 bg-gray-950 px-3 py-2 text-sm text-gray-100 placeholder-gray-600 focus:border-indigo-500 focus:outline-none';
const LABEL = 'mt-4 block text-xs font-semibold uppercase tracking-wide text-gray-500';

interface Props {
  /** Absent when adding somebody new. */
  member?: AdminUserRow;
  roles: RbacRole[];
  onClose: () => void;
  onDone: () => void;
}

/** Add a person, or give an existing one a new temporary password. Both end
 *  on the same screen: the password, shown once. */
export function MemberPasswordModal({ member, roles, onClose, onDone }: Props) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState(roles.some((r) => r.name === 'infosec') ? 'infosec' : (roles[0]?.name ?? ''));
  const [reason, setReason] = useState('');
  const [confirmAdmin, setConfirmAdmin] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [issued, setIssued] = useState<TemporaryPassword | null>(null);

  const grantingAdmin = !member && role === 'admin';
  const canSave =
    !saving && reason.trim() && (member || (name.trim() && email.trim() && role)) && (!grantingAdmin || confirmAdmin);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!canSave) return;
    setSaving(true);
    setError(null);
    try {
      setIssued(
        member
          ? await adminUsersApi.resetPassword(member.id, reason.trim())
          : await adminUsersApi.createUser({
              email: email.trim(),
              username: name.trim(),
              role_names: [role],
              reason: reason.trim(),
            }),
      );
      onDone();
    } catch (e) {
      setError(serverMessage(e, member ? 'The password could not be reset.' : 'The user could not be added.'));
    } finally {
      setSaving(false);
    }
  };

  // The clipboard needs HTTPS or localhost. Elsewhere the text is selected by hand.
  const canCopy = typeof navigator !== 'undefined' && Boolean(navigator.clipboard);
  const copy = async (value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      toast.success('Copied');
    } catch {
      toast.error('Could not copy. Select the password and copy it by hand.');
    }
  };

  const title = member ? 'Reset password' : 'Add user';
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-2xl border border-gray-800 bg-gray-900 p-6 shadow-2xl"
      >
        <h3 className="text-base font-semibold text-gray-100">{title}</h3>

        {issued ? (
          <>
            <p className="mt-2 text-sm text-gray-300">
              Give this temporary password to <strong>{issued.user.username || issued.user.email}</strong>. They sign in
              with <strong>{issued.user.email}</strong> and then choose their own.
            </p>
            {issued.email_status === 'sent' && (
              <p className="mt-2 text-sm text-gray-400">
                Prahari emailed them that the account is waiting. The password is not in that email.
              </p>
            )}
            {issued.email_status === 'failed' && (
              <p className="mt-2 text-sm text-amber-300">Prahari could not email them, so tell them yourself.</p>
            )}
            <div className="mt-4 flex items-center gap-3 rounded-lg border border-gray-700 bg-gray-950 px-4 py-3">
              <code data-testid="temporary-password" className="flex-1 select-all break-all text-lg tracking-wide text-gray-100">
                {issued.temporary_password}
              </code>
              {canCopy && (
                <button
                  type="button"
                  onClick={() => copy(issued.temporary_password)}
                  className="rounded-lg border border-gray-700 px-3 py-1.5 text-xs text-gray-200 hover:bg-gray-800"
                >
                  Copy
                </button>
              )}
            </div>
            <p className="mt-3 rounded-lg border border-amber-800/60 bg-amber-950/30 px-3 py-2 text-sm text-amber-200">
              It is shown only now. It works until {new Date(issued.expires_at).toLocaleString()}. If it is lost, reset the
              password again.
            </p>
            <div className="mt-5 flex justify-end">
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                Done
              </button>
            </div>
          </>
        ) : (
          <form onSubmit={save} noValidate>
            {member ? (
              <p className="mt-2 text-sm text-gray-400">
                {member.email} is signed out everywhere, and the current password stops working. You get a temporary one to
                hand over.
              </p>
            ) : (
              <>
                <label className={LABEL}>
                  Name
                  <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} className={FIELD} autoFocus />
                </label>
                <label className={LABEL}>
                  Email
                  <input
                    type="email"
                    autoCapitalize="off"
                    spellCheck={false}
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className={FIELD}
                  />
                </label>
                <label className={LABEL}>
                  Role
                  <select
                    value={role}
                    onChange={(e) => {
                      setRole(e.target.value);
                      setConfirmAdmin(false);
                    }}
                    className={FIELD}
                  >
                    {roles.map((r) => (
                      <option key={r.id} value={r.name}>
                        {r.label || r.name}
                      </option>
                    ))}
                  </select>
                </label>
                <p className="mt-1 text-xs text-gray-500">
                  {roles.find((r) => r.name === role)?.description} Isolating a computer takes one person to ask and an
                  administrator to approve.
                </p>
              </>
            )}
            <label className={LABEL}>
              Reason (kept in the audit log)
              <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} className={FIELD} />
            </label>
            {grantingAdmin && (
              <label className="mt-3 flex items-start gap-2 rounded-lg border border-amber-800/60 bg-amber-950/30 px-3 py-2 text-sm text-amber-200">
                <input type="checkbox" checked={confirmAdmin} onChange={(e) => setConfirmAdmin(e.target.checked)} className="mt-0.5" />
                <span>An administrator controls everything here: users, roles, connections and the audit log.</span>
              </label>
            )}
            {error && (
              <p role="alert" className="mt-3 rounded-lg border border-red-900/60 bg-red-950/40 px-3 py-2 text-sm text-red-300">
                {error}
              </p>
            )}
            <div className="mt-5 flex justify-end gap-3">
              <button type="button" onClick={onClose} className="rounded-lg px-4 py-2 text-sm text-gray-400 hover:bg-gray-800">
                Cancel
              </button>
              <button
                type="submit"
                disabled={!canSave}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {saving ? 'Saving…' : title}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
