/**
 * Pure helpers for the season → Grand Prix → session → driver → lap
 * selectors. Kept free of React so the rules are unit-tested
 * (selection.test.js) and shared by every page that needs them.
 *
 * Principle: when data for a level arrives, keep every existing choice that
 * is still valid and only replace the ones that are not.
 */

export const SESSION_ORDER = ['R', 'Q', 'S', 'SQ', 'SS', 'FP3', 'FP2', 'FP1'];
const DRIVER_RE = /^[A-Z]{3}$/;

export function completedEvents(events = []) {
  return events.filter((e) => e.sessions?.some((s) => s.status === 'completed'));
}

/** Latest Grand Prix that has at least one completed session. */
export function defaultRound(events = []) {
  const done = completedEvents(events);
  return done.length ? done[done.length - 1].round : null;
}

/** Sessions for an event, with a reason when one cannot be selected. */
export function sessionOptions(event) {
  if (!event) return [];
  return [...event.sessions]
    .sort((a, b) => SESSION_ORDER.indexOf(a.id) - SESSION_ORDER.indexOf(b.id))
    .map((s) => ({
      ...s,
      disabled: s.status !== 'completed',
      reason: s.status !== 'completed' ? 'Not run yet' : null,
    }));
}

export function defaultSession(event, preferred = 'Q') {
  const options = sessionOptions(event).filter((s) => !s.disabled);
  if (!options.length) return null;
  return (options.find((s) => s.id === preferred) || options[0]).id;
}

/** Keep the round if it exists and has completed sessions, else the latest one. */
export function reconcileRound(events, round) {
  const ok = completedEvents(events).some((e) => e.round === Number(round));
  return ok ? Number(round) : defaultRound(events);
}

export function reconcileSession(event, session, preferred = 'Q') {
  const valid = sessionOptions(event).some((s) => s.id === session && !s.disabled);
  return valid ? session : defaultSession(event, preferred);
}

/** Keep chosen drivers that are in the entry list; fill gaps with the top finishers. */
export function reconcileDrivers(drivers = [], chosen = []) {
  const codes = drivers.map((d) => d.driver);
  const out = chosen.map((c) => (codes.includes(c) ? c : null));
  for (let i = 0; i < out.length; i += 1) {
    if (!out[i]) out[i] = codes.find((c) => !out.includes(c)) || null;
  }
  return out;
}

export function parseLap(value) {
  if (value == null || value === '' || value === 'fastest') return 'fastest';
  const n = Number(value);
  return Number.isInteger(n) && n >= 1 && n <= 100 ? n : 'fastest';
}

/** Read a selection from URL query parameters, ignoring anything malformed. */
export function parseSelection(params, { minYear = 2018, maxYear = new Date().getUTCFullYear() } = {}) {
  const get = (k) => (params && typeof params.get === 'function' ? params.get(k) : params?.[k]) ?? null;
  const year = Number(get('year'));
  const round = Number(get('round'));
  const session = get('session');
  const d1 = (get('d1') || '').toUpperCase();
  const d2 = (get('d2') || '').toUpperCase();
  return {
    year: Number.isInteger(year) && year >= minYear && year <= maxYear ? year : null,
    round: Number.isInteger(round) && round >= 1 && round <= 30 ? round : null,
    session: SESSION_ORDER.includes(session) ? session : null,
    d1: DRIVER_RE.test(d1) ? d1 : null,
    d2: DRIVER_RE.test(d2) ? d2 : null,
    lap1: parseLap(get('lap1')),
    lap2: parseLap(get('lap2')),
  };
}

/** Selection → query string (only complete, non-default parts). */
export function selectionToQuery(sel) {
  const params = new URLSearchParams();
  for (const key of ['year', 'round', 'session', 'd1', 'd2']) {
    if (sel[key] != null && sel[key] !== '') params.set(key, String(sel[key]));
  }
  if (sel.lap1 && sel.lap1 !== 'fastest') params.set('lap1', String(sel.lap1));
  if (sel.lap2 && sel.lap2 !== 'fastest') params.set('lap2', String(sel.lap2));
  return params.toString();
}

export function isComplete(sel) {
  return Boolean(sel.year && sel.round && sel.session && sel.d1 && sel.d2 && !(sel.d1 === sel.d2 && sel.lap1 === sel.lap2));
}
