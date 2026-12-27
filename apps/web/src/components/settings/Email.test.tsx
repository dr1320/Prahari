/** The email screens with the real API client; only `fetch` is played. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }));

import { describeCron, ReportSchedules, toCron } from '@/components/reports/ReportSchedules';
import { splitAddresses } from './emailApi';
import { EmailSettingsView } from './EmailSettingsView';
import { SubscriptionForm } from './SubscriptionForm';

let replies: Record<string, [number, unknown]>;
let sent: { method: string; path: string; body: Record<string, unknown> }[];
const NONE = {
  host: '', port: 587, security: 'starttls', auth_method: 'password', username: '', oauth_token_url: '', oauth_client_id: '',
  oauth_scope: '', ca_certificate: '', sender: '', sender_name: '', reply_to: '', console_url: '', include_details: false,
  source: 'none', has_secret: false, default_console_url: 'http://localhost:3000', last_sent_at: null, last_error: '', last_error_at: null,
};
const QUIET = { min_severity: 'off', frequency: 'immediate', approvals: false, addresses: [], account_address: 'me@example.com', ready: true };
const wrote = (path: string) => sent.find((s) => s.method !== 'GET' && s.path === path)?.body;

beforeEach(() => {
  sent = [];
  replies = { 'GET /api/v1/email/settings': [200, NONE], 'GET /api/v1/email/shared': [200, QUIET], 'GET /api/v1/email/me': [200, QUIET] };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), 'http://x').pathname;
      const method = init?.method ?? 'GET';
      sent.push({ method, path, body: init?.body ? JSON.parse(String(init.body)) : {} });
      const [status, body] = replies[`${method} ${path}`] ?? [404, {}];
      return new Response(status === 204 ? null : JSON.stringify(body), { status });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the mail server', () => {
  it('is any server, with a password that is sent once', async () => {
    replies['PUT /api/v1/email/settings'] = [200, { ...NONE, host: 'mail.corp.example', sender: 'soc@corp.example', source: 'console', has_secret: true }];
    render(<EmailSettingsView />);
    await userEvent.type(await screen.findByLabelText('Server name'), 'mail.corp.example');
    await userEvent.selectOptions(screen.getByLabelText('Encryption'), 'tls');
    expect(screen.getByLabelText('Port')).toHaveValue(465);
    await userEvent.type(screen.getByLabelText('User name'), 'soc');
    await userEvent.type(screen.getByLabelText(/^Password/), 'pw');
    await userEvent.type(screen.getByLabelText(/^Sender address/), 'soc@corp.example');
    await userEvent.click(screen.getAllByRole('button', { name: 'Save' })[0]);

    await waitFor(() => expect(wrote('/api/v1/email/settings')).toBeDefined());
    expect(wrote('/api/v1/email/settings')).toMatchObject({
      host: 'mail.corp.example', port: 465, security: 'tls', auth_method: 'password', username: 'soc', secret: 'pw',
      console_url: window.location.origin,
    });
    expect(await screen.findByPlaceholderText(/leave empty to keep it/i)).toHaveValue('');
  });

  it('keeps an unusual port, and fills in Microsoft 365', async () => {
    render(<EmailSettingsView />);
    const port = await screen.findByLabelText('Port');
    await userEvent.clear(port);
    await userEvent.type(port, '2525');
    await userEvent.selectOptions(screen.getByLabelText('Encryption'), 'tls');
    expect(port).toHaveValue(2525);
    await userEvent.click(screen.getByRole('button', { name: 'Microsoft 365' }));
    expect(screen.getByLabelText('Server name')).toHaveValue('smtp.office365.com');
    expect(screen.getByLabelText('Sign-in')).toHaveValue('oauth2');
    expect(screen.getByLabelText(/^Client secret/)).toBeInTheDocument();
  });

  it('shows why a save and a test failed', async () => {
    replies['GET /api/v1/email/settings'] = [200, { ...NONE, host: 'm', sender: 's@x.y', source: 'console', last_error: 'refused the sign-in (535)' }];
    replies['PUT /api/v1/email/settings'] = [400, { detail: 'Enter the password again' }];
    replies['POST /api/v1/email/test'] = [200, { status: 'failed', detail: 'The mail server did not answer.' }];
    render(<EmailSettingsView />);
    expect(await screen.findByText(/The last email failed: refused the sign-in/)).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole('button', { name: 'Save' })[0]);
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter the password again');
    await userEvent.type(screen.getByLabelText('Send it to'), 'me@example.com');
    await userEvent.click(screen.getByRole('button', { name: 'Send test email' }));
    expect(await screen.findByRole('status')).toHaveTextContent('did not answer');
  });
});

describe('what a person receives', () => {
  it('is saved on the server, not in the browser', async () => {
    replies['PUT /api/v1/email/me'] = [200, { ...QUIET, min_severity: 'high' }];
    render(<SubscriptionForm whose="me" />);
    await userEvent.selectOptions(await screen.findByLabelText('Email alerts'), 'high');
    await userEvent.click(screen.getByRole('checkbox'));
    await userEvent.type(screen.getByLabelText(/^Send to/), 'a@x.y; b@x.y');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(wrote('/api/v1/email/me')).toEqual({
        min_severity: 'high', frequency: 'immediate', approvals: true, addresses: ['a@x.y', 'b@x.y'],
      }),
    );
  });

  it('says when nothing can be sent yet, and when it could not be read', async () => {
    replies['GET /api/v1/email/me'] = [200, { ...QUIET, ready: false }];
    render(<SubscriptionForm whose="me" />);
    expect(await screen.findByText(/No mail server is set up/)).toBeInTheDocument();
    cleanup();
    replies['GET /api/v1/email/me'] = [500, {}];
    render(<SubscriptionForm whose="me" />);
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be loaded');
    expect(screen.queryByLabelText('Email alerts')).not.toBeInTheDocument();
  });
});

describe('scheduled reports', () => {
  it('writes schedules the server can read, and reads them back in words', () => {
    expect([toCron('daily', 1, '07:05'), toCron('weekly', 1, '09:00'), toCron('monthly', 1, '09:30')]).toEqual([
      '5 7 * * *', '0 9 * * 1', '30 9 1 * *',
    ]);
    expect([describeCron('5 7 * * *'), describeCron('0 9 * * 1'), describeCron('30 9 1 * *'), describeCron('*/5 * * * *')]).toEqual([
      'Every day at 07:05', 'Every Monday at 09:00', 'Monthly on day 1, at 09:30', '*/5 * * * *',
    ]);
    expect(splitAddresses(' a@x.y,\nb@x.y;a@x.y ')).toEqual(['a@x.y', 'b@x.y']);
  });

  it('shows the last outcome and does not call a failed read empty', async () => {
    replies['GET /api/v1/reports/templates'] = [200, [{ id: 't1', name: 'Weekly security report', cron_schedule: '0 9 * * 1', timezone: 'Asia/Kolkata', recipients: ['ciso@x.y'] }]];
    replies['GET /api/v1/reports/artefacts'] = [200, [{ id: 'a', template_id: 't1', created_at: '2027-01-04T03:30:00Z', delivery_status: 'failed', delivery_detail: 'no such mailbox' }]];
    render(<ReportSchedules />);
    expect(await screen.findByText(/Every Monday at 09:00 \(Asia\/Kolkata\) · ciso@x.y/)).toBeInTheDocument();
    expect(screen.getByText(/Failed .*no such mailbox/)).toBeInTheDocument();
    cleanup();
    replies['GET /api/v1/reports/templates'] = [500, {}];
    render(<ReportSchedules />);
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByText(/No reports are scheduled/)).not.toBeInTheDocument();
  });
});
