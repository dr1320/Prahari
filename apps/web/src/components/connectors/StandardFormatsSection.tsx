'use client';

import { useMemo, useState } from 'react';
import Link from 'next/link';
import useSWR from 'swr';
import { clsx } from 'clsx';
import toast from 'react-hot-toast';
import { connectorsApi, type SyslogStatus } from '@/lib/api';
import { docs } from '@/lib/docs';

export interface StandardFormatEntry {
  id: string;
  name: string;
  category: string;
  templateId: string;
  /** Exact inbox template_id to pre-select when minting a token. */
  mintTemplateId: string;
  transport: string;
  summary: string;
  keywords: string[];
  steps: string[];
  snippet?: string;
  caveat?: string;
  docPath: string;
}

export const STANDARD_LOG_FORMATS: StandardFormatEntry[] = [
  {
    id: 'pfsense-opnsense',
    name: 'pfSense & OPNsense',
    category: 'Firewall · Syslog',
    templateId: 'syslog',
    mintTemplateId: 'syslog',
    transport: 'UDP / TCP :5514',
    summary:
      'Parses filterlog (IPv4 & IPv6), php-fpm/audit/configd events, and Suricata/Snort alerts sent over syslog.',
    keywords: ['pfsense', 'opnsense', 'freebsd', 'filterlog', 'firewall', 'snort', 'suricata', 'syslog'],
    steps: [
      'Mint an ingest token with the syslog template under Connectors → Universal capture (push).',
      'Set PRAHARI_SYSLOG_TOKEN and PRAHARI_SYSLOG_TIMEZONE (e.g. Asia/Kolkata) in .env.',
      'Start with the syslog overlay so port 5514 is published.',
      'OPNsense: System → Settings → Logging → Remote. pfSense: Status → System Logs → Settings → Remote Logging.',
      'Verify received counts at http://localhost:8081/readyz.',
    ],
    snippet: [
      'PRAHARI_SYSLOG_TOKEN=<minted-syslog-token>',
      'PRAHARI_SYSLOG_TIMEZONE=Asia/Kolkata',
      'docker compose -f docker-compose.yml -f infra/compose/docker-compose.syslog.yml up -d',
    ].join('\n'),
    caveat:
      'If a firewall omits its hostname (as pfSense does by default), Prahari falls back to the sender IP address. Enable sending hostnames on the firewall for friendly device names.',
    docPath: 'connectors/firewalls',
  },
  {
    id: 'enterprise-firewalls',
    name: 'Cisco, Palo Alto, FortiGate, Sophos, Check Point',
    category: 'Firewall · Syslog',
    templateId: 'syslog',
    mintTemplateId: 'syslog',
    transport: 'UDP / TCP :5514',
    summary:
      'Native syslog parsers for Cisco ASA/FTD, Palo Alto PAN-OS (CSV), FortiGate (default), Sophos SFOS, and Check Point Log Exporter.',
    keywords: [
      'cisco',
      'asa',
      'ftd',
      'firepower',
      'palo alto',
      'pan-os',
      'panos',
      'fortigate',
      'fortinet',
      'sophos',
      'sfos',
      'check point',
      'checkpoint',
      'firewall',
      'syslog',
    ],
    steps: [
      'Mint an ingest token with the syslog template under Connectors → Universal capture (push).',
      'Set PRAHARI_SYSLOG_TOKEN and PRAHARI_SYSLOG_TIMEZONE in .env (for devices sending local time without a zone).',
      'Start with infra/compose/docker-compose.syslog.yml and point the appliance at port 5514 (UDP or TCP).',
      'Use each vendor’s default syslog format (not CEF/CSV for FortiGate; default CSV for PAN-OS).',
      'Verify received counts at http://localhost:8081/readyz.',
    ],
    snippet: [
      'PRAHARI_SYSLOG_TOKEN=<minted-syslog-token>',
      'PRAHARI_SYSLOG_TIMEZONE=Asia/Kolkata',
      'docker compose -f docker-compose.yml -f infra/compose/docker-compose.syslog.yml up -d',
    ].join('\n'),
    docPath: 'connectors/firewalls',
  },
  {
    id: 'syslog',
    name: 'Syslog (RFC 5424 / RFC 3164)',
    category: 'Standard format',
    templateId: 'syslog',
    mintTemplateId: 'syslog',
    transport: 'UDP / TCP :5514',
    summary:
      'Direct syslog listener for Linux hosts, proxies, load balancers, and network gear. Supports octet-counting and newline TCP framing.',
    keywords: ['syslog', 'rfc 5424', 'rfc5424', 'rfc 3164', 'rfc3164', 'rsyslog', 'syslog-ng', 'linux'],
    steps: [
      'Mint an ingest token with the syslog template.',
      'Set PRAHARI_SYSLOG_TOKEN in .env and start with infra/compose/docker-compose.syslog.yml.',
      'Forward from rsyslog/syslog-ng to <prahari-host>:5514.',
    ],
    snippet: [
      '*.* @@prahari-ingest.internal:5514    # TCP',
      '*.* @prahari-ingest.internal:5514     # UDP',
    ].join('\n'),
    docPath: 'connectors/syslog-listener',
  },
  {
    id: 'cef-leef',
    name: 'CEF & LEEF',
    category: 'Standard format',
    templateId: 'cef-syslog / leef-syslog',
    mintTemplateId: 'syslog',
    transport: 'UDP / TCP :5514',
    summary:
      'ArcSight Common Event Format (CEF) and IBM QRadar LEEF carried inside syslog lines. Promoted directly to OCSF Security Findings.',
    keywords: ['cef', 'leef', 'arcsight', 'qradar', 'syslog', 'security finding'],
    steps: [
      'One syslog token covers RFC 5424, RFC 3164, CEF, and LEEF on the same port.',
      'Enable the syslog listener with infra/compose/docker-compose.syslog.yml.',
      'Point the emitting device at <prahari-host>:5514; CEF: and LEEF: anchors are detected automatically.',
    ],
    docPath: 'connectors/syslog-listener',
  },
  {
    id: 'otlp-logs',
    name: 'OpenTelemetry Logs (OTLP)',
    category: 'Standard format',
    templateId: 'otlp-logs',
    mintTemplateId: 'otlp-logs',
    transport: 'HTTP /v1/logs',
    summary:
      'Accepts OTLP logs directly from OpenTelemetry Collectors, Fluent Bit, or Vector with Bearer token authentication.',
    keywords: ['otlp', 'opentelemetry', 'otel', 'collector', 'fluent bit', 'vector', 'http'],
    steps: [
      'Mint an ingest token with the otlp-logs template.',
      'Enable the receiver with PRAHARI_OTLP_LOGS_ENABLED=true on the ingest service.',
      'Configure your exporter endpoint to /v1/logs with Authorization: Bearer <token>.',
    ],
    snippet: [
      'PRAHARI_OTLP_LOGS_ENABLED=true',
      'OTEL_EXPORTER_OTLP_LOGS_ENDPOINT=http://localhost:8081/v1/logs',
      'OTEL_EXPORTER_OTLP_HEADERS="Authorization=Bearer <minted-otlp-token>"',
    ].join('\n'),
    docPath: 'connectors/otlp-logs',
  },
  {
    id: 'splunk-hec',
    name: 'Splunk HEC',
    category: 'Standard format',
    templateId: 'splunk-hec',
    mintTemplateId: 'splunk-hec',
    transport: 'HTTP push',
    summary:
      'Accepts HTTP Event Collector shaped JSON payloads using a tenant-scoped inbox token — useful for forwarders that already speak HEC.',
    keywords: ['splunk', 'hec', 'http event collector', 'forwarder', 'json'],
    steps: [
      'Mint an ingest token with the splunk-hec template under Connectors → Universal capture (push).',
      'Point your forwarder at the minted push URL with its Authorization header.',
    ],
    docPath: 'operations/credentials',
  },
  {
    id: 'suricata-zeek',
    name: 'Suricata & Zeek',
    category: 'NDR · Push',
    templateId: 'suricata / zeek',
    mintTemplateId: 'suricata',
    transport: 'HTTP push or Syslog',
    summary:
      'Ingest Suricata EVE JSON alerts/flows and Zeek logs over the HTTP inbox, or send Suricata alerts directly to the syslog listener.',
    keywords: ['suricata', 'zeek', 'eve', 'eve json', 'ids', 'ndr', 'snort'],
    steps: [
      'Mint a suricata or zeek inbox token under Connectors → Universal capture (push).',
      'Ship EVE JSON / Zeek JSON lines to the minted URL (or forward Suricata alerts via syslog :5514).',
    ],
    docPath: 'connectors/zeek_suricata',
  },
  {
    id: 'generic-json',
    name: 'Generic JSON',
    category: 'Standard format',
    templateId: 'generic-json',
    mintTemplateId: 'generic-json',
    transport: 'HTTP push',
    summary:
      'Catch-all HTTPS/HTTP JSON endpoint for custom apps, scripts, Logstash, Vector, or Fluent Bit when no dedicated connector exists.',
    keywords: ['json', 'ndjson', 'webhook', 'http', 'logstash', 'fluent', 'vector', 'custom'],
    steps: [
      'Mint an ingest token with the generic-json template under Connectors → Universal capture (push).',
      'POST JSON events to the minted URL using the token shown once on creation.',
    ],
    docPath: 'operations/credentials',
  },
];

interface StandardFormatsSectionProps {
  /** Show a link to /connectors?template=...#push-tokens (used on /onboarding). */
  showConnectorsLink?: boolean;
  /** Callback to open InboxTokensPanel with the matching template pre-selected (used on /connectors). */
  onMintTemplate?: (templateId: string) => void;
  /** Default expanded entry id (optional). */
  defaultExpandedId?: string | null;
}

export function StandardFormatsSection({
  showConnectorsLink = false,
  onMintTemplate,
  defaultExpandedId = null,
}: StandardFormatsSectionProps) {
  const [query, setQuery] = useState('');
  const [expandedId, setExpandedId] = useState<string | null>(defaultExpandedId);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return STANDARD_LOG_FORMATS;
    return STANDARD_LOG_FORMATS.filter((entry) => {
      const hay = [
        entry.name,
        entry.category,
        entry.templateId,
        entry.transport,
        entry.summary,
        ...entry.keywords,
      ]
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  }, [query]);

  const copySnippet = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success('Copied setup snippet');
    } catch {
      toast.error('Could not copy to clipboard');
    }
  };

  const { data: syslogStatus, error: syslogError } = useSWR<SyslogStatus>(
    'connectors:syslog-status',
    () => connectorsApi.syslogStatus(),
    { refreshInterval: 15_000, revalidateOnFocus: false },
  );

  return (
    <section className="mb-12" aria-labelledby="standard-formats-heading">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3 mb-4">
        <div>
          <h2
            id="standard-formats-heading"
            className="text-sm font-medium text-gray-300 uppercase tracking-wider"
          >
            Firewalls &amp; standard log formats (push)
          </h2>
          <p className="text-xs text-gray-500 mt-1">
            Already supported by the ingest service — push over syslog, OTLP, or HTTP without polling credentials.
          </p>
        </div>
        <div className="relative w-full sm:w-72">
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search pfSense, OPNsense, CEF, OTLP…"
            aria-label="Search firewalls and standard log formats"
            className="w-full rounded-lg border border-gray-800 bg-gray-900/80 px-3 py-1.5 text-xs text-gray-200 placeholder:text-gray-500 focus:border-blue-500/50 focus:outline-none"
          />
        </div>
      </div>

      {/* Live syslog listener health (from ingest /readyz via API) */}
      <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border border-gray-800/80 bg-gray-900/40 px-3.5 py-2 text-xs">
        <span className="inline-flex items-center gap-2 font-medium text-gray-300">
          <span
            className={clsx(
              'h-2 w-2 rounded-full',
              syslogError || !syslogStatus
                ? 'bg-gray-500'
                : syslogStatus.state === 'listening'
                  ? 'bg-emerald-400'
                  : syslogStatus.state === 'disabled'
                    ? 'bg-gray-400'
                    : 'bg-amber-400',
            )}
          />
          Syslog listener:
        </span>
        {syslogError ? (
          <span className="text-gray-400">Status unavailable</span>
        ) : !syslogStatus ? (
          <span className="text-gray-500">Checking…</span>
        ) : syslogStatus.state === 'listening' ? (
          <>
            <span className="text-emerald-300">Listening</span>
            {syslogStatus.received !== null && (
              <span className="text-gray-300">
                {syslogStatus.received.toLocaleString()} received
              </span>
            )}
            {syslogStatus.rejected !== null && (
              <span
                className={clsx(
                  syslogStatus.rejected > 0 ? 'text-amber-300' : 'text-gray-400',
                )}
              >
                {syslogStatus.rejected.toLocaleString()} rejected
              </span>
            )}
            {syslogStatus.last_error && (
              <span className="text-amber-300 truncate max-w-md" title={syslogStatus.last_error}>
                Last error: {syslogStatus.last_error}
              </span>
            )}
          </>
        ) : syslogStatus.state === 'disabled' ? (
          <span className="text-gray-400">Disabled (start with docker-compose.syslog.yml)</span>
        ) : (
          <span className="text-amber-300">
            {syslogStatus.detail ?? 'Unavailable'}
          </span>
        )}
      </div>

      {filtered.length === 0 ? (
        <div className="rounded-xl border border-gray-800 bg-gray-900/40 p-4 text-xs text-gray-400">
          No standard log format matches &ldquo;{query}&rdquo;. Try searching for pfSense, OPNsense, FortiGate, CEF, LEEF, OTLP, or JSON.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {filtered.map((entry) => {
            const isOpen = expandedId === entry.id;
            return (
              <div
                key={entry.id}
                className={clsx(
                  'rounded-xl border transition-colors',
                  isOpen
                    ? 'border-blue-500/40 bg-gray-900/90'
                    : 'border-gray-800 bg-gray-900/50 hover:border-gray-700',
                )}
              >
                <button
                  type="button"
                  onClick={() => setExpandedId(isOpen ? null : entry.id)}
                  aria-expanded={isOpen}
                  className="w-full text-left px-4 py-3.5"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-gray-100">{entry.name}</div>
                      <div className="text-[11px] text-gray-500 mt-0.5">
                        {entry.category} · {entry.transport}
                      </div>
                    </div>
                    <span className="shrink-0 text-[10px] uppercase tracking-wider text-blue-300 bg-blue-500/10 border border-blue-500/20 px-1.5 py-0.5 rounded">
                      {isOpen ? 'Hide' : 'Setup'}
                    </span>
                  </div>
                  <p className="text-xs text-gray-400 mt-2 leading-relaxed">{entry.summary}</p>
                </button>

                {isOpen && (
                  <div className="border-t border-gray-800 px-4 py-3.5 space-y-3 text-xs">
                    <div>
                      <p className="text-[11px] uppercase tracking-wider text-gray-500 mb-1.5">
                        Setup steps (template:{' '}
                        <code className="font-mono text-gray-300">{entry.templateId}</code>)
                      </p>
                      <ol className="list-decimal list-inside space-y-1 text-gray-300 marker:text-gray-500">
                        {entry.steps.map((step, i) => (
                          <li key={i}>{step}</li>
                        ))}
                      </ol>
                    </div>

                    {entry.snippet && (
                      <div className="relative">
                        <pre className="overflow-x-auto rounded-lg border border-gray-800 bg-gray-950/80 p-3 font-mono text-[11px] text-gray-200 leading-relaxed">
                          {entry.snippet}
                        </pre>
                        <button
                          type="button"
                          onClick={() => copySnippet(entry.snippet!)}
                          className="absolute top-2 right-2 rounded border border-gray-700 bg-gray-900 px-2 py-0.5 text-[10px] text-gray-300 hover:border-gray-500 hover:text-white transition-colors"
                        >
                          Copy
                        </button>
                      </div>
                    )}

                    {entry.caveat && (
                      <p className="text-[11px] text-amber-300/90 bg-amber-500/5 border border-amber-500/20 rounded-lg px-3 py-2 leading-relaxed">
                        {entry.caveat}
                      </p>
                    )}

                    <div className="flex flex-wrap items-center gap-4 pt-1">
                      {showConnectorsLink ? (
                        <Link
                          href={`/connectors?template=${encodeURIComponent(entry.mintTemplateId)}#push-tokens`}
                          className="text-blue-400 hover:text-blue-300 transition-colors"
                        >
                          Mint {entry.mintTemplateId} token in Connectors →
                        </Link>
                      ) : onMintTemplate ? (
                        <button
                          type="button"
                          onClick={() => onMintTemplate(entry.mintTemplateId)}
                          className="text-blue-400 hover:text-blue-300 transition-colors"
                        >
                          Mint {entry.mintTemplateId} token below ↓
                        </button>
                      ) : (
                        <a
                          href="#push-tokens"
                          className="text-blue-400 hover:text-blue-300 transition-colors"
                        >
                          Mint push token below ↓
                        </a>
                      )}
                      <a
                        href={docs(entry.docPath)}
                        target="_blank"
                        rel="noreferrer"
                        className="text-gray-300 hover:text-white transition-colors"
                      >
                        Open setup guide →
                      </a>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
