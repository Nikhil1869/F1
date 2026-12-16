import { describe, expect, it } from 'vitest';
import {
  defaultRound, isComplete, parseSelection, reconcileDrivers, reconcileRound, reconcileSession,
  selectionToQuery, sessionOptions,
} from '../selection';

const events = [
  { round: 1, name: 'A', sessions: [{ id: 'Q', status: 'completed' }, { id: 'R', status: 'completed' }] },
  { round: 2, name: 'B', sessions: [{ id: 'SQ', status: 'completed' }, { id: 'S', status: 'completed' }, { id: 'Q', status: 'upcoming' }, { id: 'R', status: 'upcoming' }] },
  { round: 3, name: 'C', sessions: [{ id: 'Q', status: 'upcoming' }, { id: 'R', status: 'upcoming' }] },
];

describe('rounds and sessions', () => {
  it('defaults to the latest Grand Prix with a completed session', () => {
    expect(defaultRound(events)).toBe(2);
  });
  it('keeps a valid round and replaces an unavailable one', () => {
    expect(reconcileRound(events, 1)).toBe(1);
    expect(reconcileRound(events, 3)).toBe(2);
    expect(reconcileRound(events, 42)).toBe(2);
  });
  it('disables sessions that have not run and explains why', () => {
    const opts = sessionOptions(events[1]);
    expect(opts.find((s) => s.id === 'Q')).toMatchObject({ disabled: true, reason: 'Not run yet' });
    expect(opts.find((s) => s.id === 'S').disabled).toBe(false);
  });
  it('keeps a valid session, otherwise prefers qualifying, otherwise the first completed', () => {
    expect(reconcileSession(events[0], 'R')).toBe('R');
    expect(reconcileSession(events[0], 'FP1')).toBe('Q');
    expect(reconcileSession(events[1], 'Q')).toBe('S');
  });
});

describe('drivers', () => {
  const drivers = [{ driver: 'VER' }, { driver: 'NOR' }, { driver: 'LEC' }];
  it('keeps chosen drivers that took part and fills gaps without duplicates', () => {
    expect(reconcileDrivers(drivers, ['LEC', 'HAM'])).toEqual(['LEC', 'VER']);
    expect(reconcileDrivers(drivers, [null, null])).toEqual(['VER', 'NOR']);
    expect(reconcileDrivers(drivers, ['NOR', 'NOR'])).toEqual(['NOR', 'NOR']);
  });
});

describe('URL round trip', () => {
  it('parses valid parameters and ignores malformed ones', () => {
    const sel = parseSelection(new URLSearchParams('year=2024&round=5&session=Q&d1=ver&d2=LEC&lap1=12&lap2=x'),
      { maxYear: 2026 });
    expect(sel).toEqual({ year: 2024, round: 5, session: 'Q', d1: 'VER', d2: 'LEC', lap1: 12, lap2: 'fastest' });
    const bad = parseSelection(new URLSearchParams('year=1900&round=99&session=XX&d1=<b>'), { maxYear: 2026 });
    expect(bad).toMatchObject({ year: null, round: null, session: null, d1: null });
  });
  it('serialises only meaningful values and detects completeness', () => {
    const sel = { year: 2024, round: 5, session: 'Q', d1: 'VER', d2: 'LEC', lap1: 'fastest', lap2: 7 };
    expect(selectionToQuery(sel)).toBe('year=2024&round=5&session=Q&d1=VER&d2=LEC&lap2=7');
    expect(isComplete(sel)).toBe(true);
    expect(isComplete({ ...sel, d2: 'VER', lap2: 'fastest', lap1: 'fastest' })).toBe(false);
    expect(isComplete({ ...sel, d2: 'VER' })).toBe(true); // same driver, different laps
  });
});
