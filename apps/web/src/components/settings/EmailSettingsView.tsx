'use client';

import { useCallback, useEffect, useState } from 'react';
import toast from 'react-hot-toast';
import { authApi, serverMessage } from '@/lib/api';
import { emailApi, type MailAuth, type MailSecurity, type MailServer, type SavedMailServer } from './emailApi';
import { SubscriptionForm } from './SubscriptionForm';

const FIELD =
  'mt-1 w-full rounded-lg border border-gray-700 bg-gray-950 px-3 py-2 text-sm text-gray-100 placeholder-gray-600 focus:border-indigo-500 focus:outline-none';
const LABEL = 'block text-sm text-gray-300';
const HINT = 'mt-1 block text-xs text-gray-500';
const CARD = 'rounded-xl border border-gray-800 bg-gray-900/40 p-5';

/** Starting points. Every field stays editable, and none is needed. */
const PRESETS: { label: string; note: string; values: Partial<MailServer> }[] = [
  {
    label: 'Microsoft 365',
    note: 'Register an application in Entra ID with the SMTP.SendAsApp permission, and allow it to send as the mailbox in Exchange. Replace YOUR-TENANT-ID in the token address.',
    values: {
      host: 'smtp.office365.com',
      port: 587,
      security: 'starttls',
      auth_method: 'oauth2',
      oauth_token_url: 'https://login.microsoftonline.com/YOUR-TENANT-ID/oauth2/v2.0/token',
      oauth_scope: 'https://outlook.office365.com/.default',
    },
  },
  {
    label: 'Google Workspace',
    note: 'Use an app password of the sending account, not its normal password.',
    values: { host: 'smtp.gmail.com', port: 587, security: 'starttls', auth_method: 'password' },
  },
  {
    label: 'Own server with sign-in',
    note: 'Exchange, Postfix, Zimbra and others. Ask your mail administrator for the name, port and account.',
    values: { host: '', port: 587, security: 'starttls', auth_method: 'password' },
  },
  {
    label: 'Internal relay, no sign-in',
    note: "Your mail administrator has to allow this server's address to send.",
    values: { host: '', port: 25, security: 'starttls', auth_method: 'none', username: '' },
  },
];

const USUAL_PORT: Record<MailSecurity, number> = { starttls: 587, tls: 465, none: 25 };

function pick(saved: SavedMailServer): MailServer {
  return {
    host: saved.host,
    port: saved.port,
    security: saved.security,
    auth_method: saved.auth_method,
    username: saved.username,
    oauth_token_url: saved.oauth_token_url,
    oauth_client_id: saved.oauth_client_id,
    oauth_scope: saved.oauth_scope,
    ca_certificate: saved.ca_certificate,
    sender: saved.sender,
    sender_name: saved.sender_name,
    reply_to: saved.reply_to,
    console_url: saved.console_url,
    include_details: saved.include_details,
  };
}

export function EmailSettingsView() {
  const [saved, setSaved] = useState<SavedMailServer | null>(null);
  const [form, setForm] = useState<MailServer | null>(null);
  const [secret, setSecret] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [recipient, setRecipient] = useState('');
  const [tested, setTested] = useState<{ status: string; detail: string } | null>(null);

  const show = useCallback((value: SavedMailServer) => {
    setSaved(value);
    const next = pick(value);
    // Where this administrator opened the console is where others open it too.
    if (value.source !== 'console') next.console_url = window.location.origin;
    setForm(next);
    setSecret('');
  }, []);

  useEffect(() => {
    let alive = true;
    emailApi
      .settings()
      .then((value) => {
        if (!alive) return;
        show(value);
        setRecipient(authApi.currentUser()?.email ?? '');
      })
      .catch((err) => alive && setError(serverMessage(err, 'The email settings could not be loaded.')));
    return () => {
      alive = false;
    };
  }, [show]);

  if (!saved || !form) {
    return error ? (
      <p role="alert" className="text-sm text-red-300">
        {error}
      </p>
    ) : (
      <p className="text-sm text-gray-500">Loading…</p>
    );
  }

  const change = (part: Partial<MailServer>) => setForm({ ...form, ...part });
  const text = (name: keyof MailServer) => ({
    value: String(form[name]),
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => change({ [name]: e.target.value }),
    className: FIELD,
    spellCheck: false,
    autoCapitalize: 'off',
  });
  const oauth = form.auth_method === 'oauth2';

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setTested(null);
    try {
      show(await emailApi.save({ ...form, secret: secret || undefined }));
      toast.success('Saved. Now send a test email.');
    } catch (err) {
      setError(serverMessage(err, 'The settings could not be saved.'));
    } finally {
      setBusy(false);
    }
  };

  const sendTest = async () => {
    setBusy(true);
    setTested(null);
    try {
      setTested(await emailApi.test(recipient.trim()));
      const now = await emailApi.settings();
      setSaved(now);
    } catch (err) {
      setTested({ status: 'failed', detail: serverMessage(err, 'The test could not be sent.') });
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!window.confirm('Remove the mail server and its password? Prahari stops sending email.')) return;
    try {
      await emailApi.remove();
      show(await emailApi.settings());
      setTested(null);
    } catch (err) {
      setError(serverMessage(err, 'The mail server could not be removed.'));
    }
  };

  return (
    <div className="max-w-3xl space-y-6">
      <form onSubmit={save} noValidate className={`${CARD} space-y-5`}>
        <header>
          <h2 className="text-base font-semibold text-gray-100">Mail server</h2>
          <p className="mt-1 text-sm text-gray-400">
            {saved.source === 'none' && 'Not set up. Pick a starting point, or fill in the form with your own details.'}
            {saved.source === 'environment' &&
              'In use from the settings file of this deployment. Saving here replaces it for this organisation.'}
            {saved.source === 'console' &&
              (saved.last_error
                ? `The last email failed: ${saved.last_error}`
                : saved.last_sent_at
                  ? `Working. Last email sent ${new Date(saved.last_sent_at).toLocaleString()}.`
                  : 'Saved. Nothing has been sent yet.')}
          </p>
        </header>

        <div>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button
                key={p.label}
                type="button"
                onClick={() => {
                  change({ oauth_token_url: '', oauth_client_id: '', oauth_scope: '', ...p.values });
                  setNote(p.note);
                }}
                className="rounded-lg border border-gray-700 px-3 py-1.5 text-sm text-gray-200 hover:bg-gray-800"
              >
                {p.label}
              </button>
            ))}
          </div>
          {note && <p className="mt-2 text-sm text-gray-400">{note}</p>}
        </div>

        <div className="grid gap-4 sm:grid-cols-[2fr_1fr_2fr]">
          <label className={LABEL}>
            Server name
            <input {...text('host')} placeholder="smtp.example.com" />
          </label>
          <label className={LABEL}>
            Port
            <input
              type="number"
              min={1}
              max={65535}
              value={form.port || ''}
              onChange={(e) => change({ port: Number(e.target.value) })}
              className={FIELD}
            />
          </label>
          <label className={LABEL}>
            Encryption
            <select
              className={FIELD}
              value={form.security}
              onChange={(e) => {
                const security = e.target.value as MailSecurity;
                // Follow the usual port, unless somebody chose an unusual one.
                const usual = form.port === USUAL_PORT[form.security];
                change({ security, port: usual ? USUAL_PORT[security] : form.port });
              }}
            >
              <option value="starttls">STARTTLS (usual on port 587)</option>
              <option value="tls">TLS (usual on port 465)</option>
              <option value="none">None (internal relay only)</option>
            </select>
          </label>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <label className={LABEL}>
            Sign-in
            <select
              className={FIELD}
              value={form.auth_method}
              onChange={(e) => change({ auth_method: e.target.value as MailAuth })}
            >
              <option value="password">User name and password</option>
              <option value="oauth2">OAuth 2.0 (modern sign-in)</option>
              <option value="none">No sign-in</option>
            </select>
          </label>
          {form.auth_method !== 'none' && (
            <label className={LABEL}>
              {oauth ? 'Mailbox to send as' : 'User name'}
              <input {...text('username')} autoComplete="off" />
            </label>
          )}
          {oauth && (
            <>
              <label className={`${LABEL} sm:col-span-2`}>
                Token address
                <input {...text('oauth_token_url')} />
              </label>
              <label className={LABEL}>
                Client ID
                <input {...text('oauth_client_id')} />
              </label>
              <label className={LABEL}>
                Scope
                <input {...text('oauth_scope')} />
              </label>
            </>
          )}
          {form.auth_method !== 'none' && (
            <label className={LABEL}>
              {oauth ? 'Client secret' : 'Password'}
              <input
                type="password"
                autoComplete="new-password"
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
                placeholder={saved.source === 'console' && saved.has_secret ? 'Saved. Leave empty to keep it.' : ''}
                className={FIELD}
              />
              <span className={HINT}>Stored encrypted, and never shown again.</span>
            </label>
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <label className={LABEL}>
            Sender address
            <input type="email" {...text('sender')} placeholder="prahari@example.com" />
            <span className={HINT}>The mail server has to allow this account to send as it.</span>
          </label>
          <label className={LABEL}>
            Sender name (optional)
            <input {...text('sender_name')} placeholder="Example SOC" />
          </label>
          <label className={LABEL}>
            Replies go to (optional)
            <input type="email" {...text('reply_to')} placeholder="soc@example.com" />
          </label>
          <label className={LABEL}>
            Console address
            <input {...text('console_url')} placeholder={saved.default_console_url} />
            <span className={HINT}>What people type to open Prahari. Links in emails go there.</span>
          </label>
        </div>

        <details>
          <summary className="cursor-pointer text-sm text-gray-300">Certificate of your own CA (optional)</summary>
          <label className={`${LABEL} mt-2`}>
            <span className={HINT}>
              Only when the mail server uses a certificate your organisation issued itself. Paste the CA certificate, in PEM form.
            </span>
            <textarea {...text('ca_certificate')} rows={5} aria-label="CA certificate" className={`${FIELD} font-mono text-xs`} />
          </label>
        </details>

        <label className="flex items-start gap-2 text-sm text-gray-300">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={form.include_details}
            onChange={(e) => change({ include_details: e.target.checked })}
          />
          <span>
            Put computer, user and address names in emails
            <span className={HINT}>
              Off, an email has the title, severity, time and a link. A title can still name a computer. Email leaves your network, so
              check your policy first.
            </span>
          </span>
        </label>

        {error && (
          <p role="alert" className="rounded-lg border border-red-900/60 bg-red-950/40 px-3 py-2 text-sm text-red-300">
            {error}
          </p>
        )}
        <div className="flex flex-wrap gap-3">
          <button
            type="submit"
            disabled={busy || !form.host || !form.sender || !form.port}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy ? 'Please wait…' : 'Save'}
          </button>
          {saved.source === 'console' && (
            <button type="button" onClick={remove} className="rounded-lg px-3 py-2 text-sm text-red-300 hover:bg-red-950/40">
              Remove
            </button>
          )}
        </div>
      </form>

      {saved.source !== 'none' && (
        <section className={`${CARD} space-y-3`}>
          <h2 className="text-base font-semibold text-gray-100">Send a test email</h2>
          <p className="text-sm text-gray-400">Uses the saved settings. Save first if you changed something.</p>
          <div className="flex flex-wrap items-end gap-3">
            <label className={`${LABEL} min-w-64 flex-1`}>
              Send it to
              <input type="email" value={recipient} onChange={(e) => setRecipient(e.target.value)} className={FIELD} />
            </label>
            <button
              type="button"
              onClick={sendTest}
              disabled={busy || !recipient.trim()}
              className="rounded-lg border border-gray-700 px-4 py-2 text-sm text-gray-100 hover:bg-gray-800 disabled:opacity-50"
            >
              Send test email
            </button>
          </div>
          {tested && (
            <p role="status" className={`text-sm ${tested.status === 'sent' ? 'text-emerald-300' : 'text-red-300'}`}>
              {tested.status === 'sent' ? 'The mail server took it. Check that it arrived, and the spam folder.' : tested.detail}
            </p>
          )}
        </section>
      )}

      <section className={`${CARD} space-y-3`}>
        <h2 className="text-base font-semibold text-gray-100">Shared mailbox</h2>
        <p className="text-sm text-gray-400">
          Send alerts to a team address. Each person also chooses their own under Settings → Notifications, and reports are scheduled
          under Reports → Weekly Report.
        </p>
        <SubscriptionForm key={saved.source} whose="shared" />
      </section>
    </div>
  );
}
