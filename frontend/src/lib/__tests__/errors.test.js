import { describe, expect, it } from 'vitest';
import { describeError, parseRetryAfter } from '../errors';

describe('describeError', () => {
  it.each([
    [400, 'invalid', false], [401, 'auth', false], [403, 'forbidden', false], [404, 'not-found', false],
    [409, 'not-ready', true], [429, 'rate-limited', true], [500, 'server', true], [503, 'provider', true],
  ])('maps HTTP %s to %s (retry=%s)', (status, kind, retry) => {
    const info = describeError({ status, message: 'x' });
    expect(info.kind).toBe(kind);
    expect(info.retry).toBe(retry);
  });
  it('treats network failures (status 0) as retryable', () => {
    expect(describeError({ status: 0, message: '' })).toMatchObject({ kind: 'network', retry: true });
  });
  it('maps unknown 5xx to the server message', () => {
    expect(describeError({ status: 599 }).kind).toBe('server');
  });
  it('passes plain strings through as messages', () => {
    expect(describeError('Pick two drivers')).toMatchObject({ title: 'Pick two drivers', retry: false });
  });
  it('explains a missing ML model instead of calling it a provider outage', () => {
    const info = describeError({ status: 503, message: 'No trained model', body: { modelAvailable: false } });
    expect(info).toMatchObject({ kind: 'model', retry: false, title: 'Prediction model not available yet' });
  });
  it('returns null when there is no error', () => {
    expect(describeError(null)).toBeNull();
  });
});

describe('parseRetryAfter', () => {
  it('parses seconds and HTTP dates', () => {
    expect(parseRetryAfter('30')).toBe(30);
    expect(parseRetryAfter(new Date(10_000 + 5_000).toUTCString(), 10_000)).toBe(5);
    expect(parseRetryAfter(null)).toBeNull();
    expect(parseRetryAfter('soon')).toBeNull();
  });
});
