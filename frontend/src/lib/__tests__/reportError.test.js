import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { _resetReportCounter, reportClientError } from '../reportError';

describe('reportClientError', () => {
  beforeEach(() => {
    _resetReportCounter();
    globalThis.fetch = vi.fn(() => Promise.resolve({ ok: true }));
  });
  afterEach(() => vi.restoreAllMocks());

  it('posts a truncated JSON report to the API log', () => {
    reportClientError(new Error('x'.repeat(900)));
    expect(fetch).toHaveBeenCalledTimes(1);
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe('/api/client-errors');
    expect(init.headers['Content-Type']).toBe('application/json');
    const body = JSON.parse(init.body);
    expect(body.message).toHaveLength(500);
    expect(body.page).toBe(window.location.pathname);
  });

  it('sends at most five reports per page load and never throws', () => {
    globalThis.fetch = vi.fn(() => { throw new Error('offline'); });
    for (let i = 0; i < 8; i += 1) expect(() => reportClientError('boom')).not.toThrow();
    expect(fetch).toHaveBeenCalledTimes(5);
  });
});
