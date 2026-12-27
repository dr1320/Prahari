import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

vi.mock('next/link', () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  ),
}));

import { StandardFormatsSection } from './StandardFormatsSection';

describe('StandardFormatsSection', () => {
  it('finds pfSense and OPNsense by search and renders local setup guide link', () => {
    render(<StandardFormatsSection showConnectorsLink />);

    const search = screen.getByRole('searchbox', {
      name: /search firewalls and standard log formats/i,
    });
    fireEvent.change(search, { target: { value: 'opnsense' } });

    const pfCard = screen.getByRole('button', { name: /pfSense & OPNsense/i });
    expect(pfCard).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /OpenTelemetry Logs/i })).toBeNull();

    fireEvent.click(pfCard);

    expect(screen.getByText(/PRAHARI_SYSLOG_TOKEN=/i)).toBeInTheDocument();
    expect(screen.getByText(/docker-compose\.syslog\.yml/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Open setup guide/i })).toHaveAttribute(
      'href',
      '/docs/connectors/firewalls',
    );
    expect(
      screen.getByRole('link', { name: /Mint syslog token in Connectors/i }),
    ).toHaveAttribute('href', '/connectors?template=syslog#push-tokens');
  });

  it('finds CEF, LEEF, and OTLP formats', () => {
    render(<StandardFormatsSection />);

    const search = screen.getByRole('searchbox', {
      name: /search firewalls and standard log formats/i,
    });

    fireEvent.change(search, { target: { value: 'cef' } });
    expect(screen.getByRole('button', { name: /CEF & LEEF/i })).toBeInTheDocument();

    fireEvent.change(search, { target: { value: 'otlp' } });
    const otlpCard = screen.getByRole('button', { name: /OpenTelemetry Logs \(OTLP\)/i });
    fireEvent.click(otlpCard);
    expect(screen.getByRole('link', { name: /Open setup guide/i })).toHaveAttribute(
      'href',
      '/docs/connectors/otlp-logs',
    );
  });
});
