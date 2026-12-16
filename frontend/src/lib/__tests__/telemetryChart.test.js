import { describe, expect, it } from 'vitest';
import { buildRows, describeComparison, hasChannel } from '../telemetryChart';

const data = {
  reference: 'VER', compare: 'LEC', session: '2024 Test GP (Q)',
  distance: [0, 10, 20],
  drivers: { VER: { speed: [100, 110, null], rpm: [null, null, null] }, LEC: { speed: [99, null, 120] } },
  delta: [0, 0.01, null],
  laps: { VER: { lap: 12, lapTimeFormatted: '1:29.500' }, LEC: { lap: 14, lapTimeFormatted: '1:29.700' } },
};

describe('buildRows', () => {
  it('keeps gaps as null instead of zero', () => {
    const rows = buildRows(data);
    expect(rows).toHaveLength(3);
    expect(rows[1]).toMatchObject({ dist: 10, a_speed: 110, b_speed: null, delta: 0.01 });
    expect(rows[2].a_speed).toBeNull();
    expect(rows.some((r) => r.a_speed === 0)).toBe(false);
  });
  it('detects channels with no data at all', () => {
    const rows = buildRows(data);
    expect(hasChannel(rows, 'speed')).toBe(true);
    expect(hasChannel(rows, 'rpm')).toBe(false);
  });
  it('returns no rows for missing data', () => {
    expect(buildRows(null)).toEqual([]);
  });
});

describe('describeComparison', () => {
  it('summarises the comparison for screen readers', () => {
    const text = describeComparison(data);
    expect(text).toContain('VER lap 12');
    expect(text).toContain('0.010 seconds behind');
  });
});
