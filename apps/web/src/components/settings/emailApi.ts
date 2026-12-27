import { apiRequest } from '@/lib/api';

export type MailSecurity = 'starttls' | 'tls' | 'none';
export type MailAuth = 'none' | 'password' | 'oauth2';
export type Severity = 'off' | 'critical' | 'high' | 'medium' | 'low';
export type Frequency = 'immediate' | 'hourly' | 'daily';

/** Mirrors `MailServer` in `services/api/app/api/v1/endpoints/email.py`. */
export interface MailServer {
  host: string;
  port: number;
  security: MailSecurity;
  auth_method: MailAuth;
  username: string;
  oauth_token_url: string;
  oauth_client_id: string;
  oauth_scope: string;
  ca_certificate: string;
  sender: string;
  sender_name: string;
  reply_to: string;
  console_url: string;
  include_details: boolean;
}

export interface SavedMailServer extends MailServer {
  source: 'console' | 'environment' | 'none';
  has_secret: boolean;
  default_console_url: string;
  last_sent_at: string | null;
  last_error: string;
  last_error_at: string | null;
}

export interface EmailSubscription {
  min_severity: Severity;
  frequency: Frequency;
  approvals: boolean;
  addresses: string[];
}

export interface SavedSubscription extends EmailSubscription {
  account_address: string;
  ready: boolean;
}

export interface ReportSchedule {
  id: string;
  name: string;
  report_type: string;
  cron_schedule: string | null;
  timezone: string;
  recipients: string[] | null;
  output_format: string;
  is_enabled: boolean;
  last_run_at: string | null;
}

export interface SentReport {
  id: string;
  template_id: string | null;
  created_at: string;
  delivery_status: 'not_attempted' | 'sent' | 'skipped' | 'failed';
  delivery_detail: string;
}

const put = (body: unknown) => ({ method: 'PUT', body: JSON.stringify(body) });
const post = (body?: unknown) => ({ method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) });

export const emailApi = {
  settings: () => apiRequest<SavedMailServer>('/api/v1/email/settings'),
  save: (body: MailServer & { secret?: string }) => apiRequest<SavedMailServer>('/api/v1/email/settings', put(body)),
  remove: () => apiRequest<void>('/api/v1/email/settings', { method: 'DELETE' }),
  test: (recipient: string) => apiRequest<{ status: string; detail: string }>('/api/v1/email/test', post({ recipient })),
  subscription: (whose: 'me' | 'shared') => apiRequest<SavedSubscription>(`/api/v1/email/${whose}`),
  subscribe: (whose: 'me' | 'shared', body: EmailSubscription) =>
    apiRequest<SavedSubscription>(`/api/v1/email/${whose}`, put(body)),
};

export const reportScheduleApi = {
  list: () => apiRequest<ReportSchedule[]>('/api/v1/reports/templates'),
  sent: () => apiRequest<SentReport[]>('/api/v1/reports/artefacts?limit=100'),
  create: (body: Omit<ReportSchedule, 'id' | 'is_enabled' | 'last_run_at'>) =>
    apiRequest<ReportSchedule>('/api/v1/reports/templates', post(body)),
  sendNow: (id: string) => apiRequest<SentReport>(`/api/v1/reports/templates/${id}/send`, post()),
  remove: (id: string) => apiRequest<void>(`/api/v1/reports/templates/${id}`, { method: 'DELETE' }),
};

/** Addresses as people type them: separated by commas, semicolons or lines. */
export function splitAddresses(text: string): string[] {
  return [...new Set(text.split(/[\s,;]+/).filter(Boolean))];
}
