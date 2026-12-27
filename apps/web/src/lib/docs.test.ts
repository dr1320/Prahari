import { describe, expect, it } from 'vitest';
import { DOCS_BASE, docs, resolveDocsUrl } from './docs';

describe('docs URL helpers', () => {
  it('defaults DOCS_BASE to same-origin /docs for offline self-hosting', () => {
    expect(DOCS_BASE).toBe('/docs');
    expect(docs('connectors/firewalls')).toBe('/docs/connectors/firewalls');
    expect(docs('/connectors/otlp-logs')).toBe('/docs/connectors/otlp-logs');
  });

  it('resolves relative /docs/* connector slugs without doubling /docs', () => {
    expect(resolveDocsUrl('/docs/connectors/aws-cloudtrail')).toBe(
      '/docs/connectors/aws-cloudtrail',
    );
    expect(resolveDocsUrl('/docs')).toBe('/docs');
    expect(resolveDocsUrl('/docs/')).toBe('/docs');
    expect(resolveDocsUrl('connectors/syslog-listener')).toBe(
      '/docs/connectors/syslog-listener',
    );
  });

  it('leaves external vendor documentation URLs untouched', () => {
    const external = 'https://docs.example.com/vendor/api-guide';
    expect(resolveDocsUrl(external)).toBe(external);
  });
});
