/** Adding a person and handing over a password, as an administrator and as the
 *  person. The API client is the real one; only `fetch` is played. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const replace = vi.fn();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace, push: vi.fn() }),
  useSearchParams: () => new URLSearchParams('next=/alerts'),
}));
vi.mock('react-hot-toast', () => ({ default: { success: vi.fn(), error: vi.fn() } }));

import LoginPage from '@/app/login/page';
import type { AdminUserRow, RbacRole } from '@/lib/api';
import { MemberPasswordModal } from './MemberPasswordModals';

const JWT = `h.${btoa(JSON.stringify({ exp: 4_000_000_000 }))}.s`;

type Reply = [number, unknown];
let replies: Record<string, Reply[]>;
let sent: { path: string; body: Record<string, unknown> }[];

beforeEach(() => {
  replies = { '/api/v1/auth/sso/status': [[200, { sso_enabled: false, local_login_enabled: true }]] };
  sent = [];
  replace.mockClear();
  window.localStorage.clear();
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), 'http://x').pathname;
      sent.push({ path, body: init?.body ? JSON.parse(String(init.body)) : {} });
      const queue = replies[path] ?? [];
      const [status, body] = (queue.length > 1 ? queue.shift() : queue[0]) ?? [404, {}];
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const role = (name: string) => ({ id: name, name, label: name, description: '', permissions: [] }) as unknown as RbacRole;
const ROLES = [role('admin'), role('infosec'), role('viewer')];
const MEMBER = { id: 'u-2', email: 'lead@example.com', username: 'Lead', provider: 'local' } as unknown as AdminUserRow;
const ISSUED = { user: MEMBER, temporary_password: 'Tmp-9xKq', expires_at: '2027-01-01T00:00:00Z' };

describe('an administrator', () => {
  it('adds a person as an analyst and sees the password once', async () => {
    replies['/api/v1/admin/users'] = [[201, ISSUED]];
    const onDone = vi.fn();
    render(<MemberPasswordModal roles={ROLES} onClose={vi.fn()} onDone={onDone} />);
    await userEvent.type(screen.getByLabelText('Name'), 'Lead');
    await userEvent.type(screen.getByLabelText('Email'), 'lead@example.com');
    expect(screen.getByRole('button', { name: 'Add user' })).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/^Reason/), 'second approver');
    await userEvent.click(screen.getByRole('button', { name: 'Add user' }));

    expect(await screen.findByTestId('temporary-password')).toHaveTextContent('Tmp-9xKq');
    expect(screen.getByText(/shown only now/i)).toBeInTheDocument();
    expect(sent[0].body).toEqual({
      email: 'lead@example.com',
      username: 'Lead',
      role_names: ['infosec'],
      reason: 'second approver',
    });
    expect(onDone).toHaveBeenCalled();
  });

  it('has to confirm before making another administrator', async () => {
    render(<MemberPasswordModal roles={ROLES} onClose={vi.fn()} onDone={vi.fn()} />);
    await userEvent.type(screen.getByLabelText('Name'), 'Boss');
    await userEvent.type(screen.getByLabelText('Email'), 'boss@example.com');
    await userEvent.type(screen.getByLabelText(/^Reason/), 'cover');
    await userEvent.selectOptions(screen.getByLabelText('Role'), 'admin');
    expect(screen.getByRole('button', { name: 'Add user' })).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox'));
    expect(screen.getByRole('button', { name: 'Add user' })).toBeEnabled();
  });

  it('reads why a reset was refused, and is shown no password', async () => {
    replies['/api/v1/admin/users/u-2/reset-password'] = [[403, { detail: 'You do not hold that authority' }]];
    render(<MemberPasswordModal member={MEMBER} roles={ROLES} onClose={vi.fn()} onDone={vi.fn()} />);
    await userEvent.type(screen.getByLabelText(/^Reason/), 'forgot it');
    await userEvent.click(screen.getByRole('button', { name: 'Reset password' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('You do not hold that authority');
    expect(screen.queryByTestId('temporary-password')).not.toBeInTheDocument();
  });
});

describe('the person', () => {
  const signIn = async () => {
    replies['/api/v1/auth/login'] = [[202, { password_change_required: true, password_token: 'tok' }]];
    render(<LoginPage />);
    await userEvent.type(screen.getByLabelText('Email'), 'lead@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'Tmp-9xKq');
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    await screen.findByTestId('choose-password');
  };
  const choose = async (next: string, repeat = next) => {
    await userEvent.clear(screen.getByLabelText(/^New password/));
    await userEvent.type(screen.getByLabelText(/^New password/), next);
    await userEvent.clear(screen.getByLabelText('Repeat the new password'));
    await userEvent.type(screen.getByLabelText('Repeat the new password'), repeat);
    await userEvent.click(screen.getByRole('button', { name: 'Save and sign in' }));
  };

  it('chooses a password before getting in', async () => {
    await signIn();
    expect(window.localStorage.length).toBe(0);
    expect(replace).not.toHaveBeenCalled();

    await choose('correct horse', 'correct house');
    expect(await screen.findByRole('alert')).toHaveTextContent('not the same');

    replies['/api/v1/auth/password/replace'] = [[200, { access_token: JWT, refresh_token: JWT }]];
    replies['/api/v1/auth/me'] = [[200, MEMBER]];
    await choose('correct horse battery');
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/alerts'));
    expect(sent.find((s) => s.path.endsWith('/replace'))?.body).toEqual({
      password_token: 'tok',
      new_password: 'correct horse battery',
    });
  });

  it('still owes a second factor where the organisation requires one', async () => {
    await signIn();
    replies['/api/v1/auth/password/replace'] = [[202, { mfa_enrollment_required: true, mfa_token: 'm' }]];
    await choose('correct horse battery');
    expect(await screen.findByTestId('mfa-challenge')).toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
  });
});
