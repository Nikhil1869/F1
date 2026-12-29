/**
 * API client for the Flask backend.
 *
 * All paths are relative: Next.js proxies /api/* to the backend (see
 * next.config.mjs). Every path used here is checked against the backend's
 * route table by tests/test_frontend_contract.py.
 */

import { parseRetryAfter } from './errors';

export class ApiError extends Error {
  constructor(message, status, body, retryAfter = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
    this.retryAfter = retryAfter;
  }
}

const FRIENDLY = {
  400: 'That request was not valid.',
  401: 'Please sign in to use this feature.',
  404: 'Not found.',
  409: 'The data is not loaded yet.',
  429: 'Too many requests — please wait a moment and try again.',
  502: 'The data provider did not respond. Please try again shortly.',
  503: 'The data provider is unavailable right now. Please try again later.',
  504: 'The request took too long. Please try again.',
};

let slowRequests = 0;

function reportSlowRequests(change) {
  slowRequests += change;
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('f1:api-wait', { detail: slowRequests }));
  }
}

async function request(url, opts = {}) {
  let waiting = false;
  const slow = setTimeout(() => {
    waiting = true;
    reportSlowRequests(1);
  }, 7000);
  try {
    const res = await fetch(url, {
      credentials: 'same-origin',
      ...opts,
      headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    });
    const body = await res.json().catch(() => null);
    opts.signal?.throwIfAborted();
    return { res, body };
  } catch (error) {
    if (opts.signal?.aborted) throw error;
    throw new ApiError('Could not reach the server. Check your connection and try again.', 0, null);
  } finally {
    clearTimeout(slow);
    if (waiting) reportSlowRequests(-1);
  }
}

/** GET/POST JSON; throws ApiError with a human-readable message on failure. */
export async function fetchJSON(url, opts = {}) {
  const { res, body } = await request(url, opts);
  if (!res.ok) {
    const message = body?.error || FRIENDLY[res.status] || `Request failed (HTTP ${res.status}).`;
    throw new ApiError(message, res.status, body, parseRetryAfter(res.headers?.get?.('Retry-After')));
  }
  return body;
}

const q = (params) =>
  new URLSearchParams(
    Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')),
  ).toString();

// Dashboard & telemetry
export const getTeamPoints = (year, round, signal) =>
  fetchJSON(year && round ? `/api/data/team-points?${q({ year, round })}` : '/api/data/team-points', { signal });
export const getTelemetry = ({ year, round, session, d1, d2, lap1 = 'fastest', lap2 = 'fastest', resolution }, signal) =>
  fetchJSON(`/api/data/telemetry?${q({ year, round, session, d1, d2, lap1, lap2, resolution })}`, { signal });

// ML (inference only — models are trained offline)
export const getUpcomingRaces = () => fetchJSON('/api/ml/upcoming_races');
export const getModelCard = () => fetchJSON('/api/ml/model');
export const predict = (year, round) => fetchJSON(`/api/ml/predict?${q({ year, round })}`);

// Chat
export const sendChat = (message, context = {}) =>
  fetchJSON('/api/chat', { method: 'POST', body: JSON.stringify({ message, context }) });

// Season
export const getSeasonStandings = (year, signal) => fetchJSON(`/api/season/standings?${q({ year })}`, { signal });

// Fantasy
export const getFantasyDrivers = () => fetchJSON('/api/fantasy/drivers');
export const simulateFantasy = (drivers, budgetMode = false) =>
  fetchJSON('/api/fantasy/simulate', { method: 'POST', body: JSON.stringify({ drivers, budgetMode }) });

// Replay (asynchronous + chunked: 202 while preparing, then chunks)
export const getReplaySessions = (year, signal) => fetchJSON(`/api/replay/sessions?${q({ year })}`, { signal });
export async function getReplayChunk({ year, round, session = 'R', chunk = 0, sampleRate = 5, retry = false, signal }) {
  const url = `/api/replay/telemetry?${q({ year, round, session, chunk, sample_rate: sampleRate, retry: retry ? 'true' : undefined })}`;
  const { res, body } = await request(url, { signal });
  if (res.status === 202) return { pending: true, ...(body || {}) };
  if (!res.ok) {
    throw new ApiError(body?.error || FRIENDLY[res.status] || 'Could not load the replay.', res.status, body,
      parseRetryAfter(res.headers?.get?.('Retry-After')));
  }
  return { pending: false, ...body };
}

// Auth (optional — only saved replays need an account)
export const login = (username, password) =>
  fetchJSON('/api/auth/login', { method: 'POST', body: JSON.stringify({ username, password }) });
export const register = (username, password) =>
  fetchJSON('/api/auth/register', { method: 'POST', body: JSON.stringify({ username, password }) });
export const logout = () => fetchJSON('/api/auth/logout', { method: 'POST' });
export const getMe = () => fetchJSON('/api/auth/me');

// Head to head
export const getH2HDrivers = (year, signal) => fetchJSON(`/api/h2h/drivers?${q({ year })}`, { signal });
export const compareH2H = (year, d1, d2, signal) => fetchJSON(`/api/h2h/compare?${q({ year, d1, d2 })}`, { signal });

// Lap times
export const getLaptimeRaces = (year) => fetchJSON(`/api/laptimes/sessions?${q({ year })}`);
export async function analyzeLaptimes(year, round, signal) {
  const url = `/api/laptimes/analysis?${q({ year, round, async: true })}`;
  const load = () => fetchJSON(url, { signal });
  const result = await load();
  if (!result?.job_id) return result;
  await waitForSession(result.job_id, signal);
  const analysis = await load();
  if (analysis?.job_id) throw new ApiError('The session was evicted. Please try again.', 503);
  return analysis;
}

// Calendar
export const getCalendar = (year, signal) => fetchJSON(`/api/calendar/season?${q({ year })}`, { signal });

// Strategy & radar
export const getStrategy = (year, round, session = 'R', signal) => fetchJSON(`/api/strategy?${q({ year, round, session })}`, { signal });
export const getRadar = (year, driver, signal) => fetchJSON(`/api/radar?${q({ year, driver })}`, { signal });

// Catalog: dependent selectors (season → Grand Prix → session → driver → lap)
export const getSeasons = () => fetchJSON('/api/seasons');
export const getEvents = (year, signal) => fetchJSON(`/api/events?${q({ year })}`, { signal });
export const getSessionDrivers = (year, round, session, signal) =>
  fetchJSON(`/api/session/drivers?${q({ year, round, session })}`, { signal });
export const getSessionLaps = (year, round, session, driver, signal) =>
  fetchJSON(`/api/session/laps?${q({ year, round, session, driver })}`, { signal });

// Async session loading
export const startSessionLoad = (year, round, session = 'R', full = false, signal) =>
  request('/api/session/load', { method: 'POST', signal, body: JSON.stringify({ year, round, session, full }) });
export const getSessionStatus = (jobId, signal) => fetchJSON(`/api/session/status/${encodeURIComponent(jobId)}`, { signal });

export async function waitForSession(jobId, signal) {
  const deadline = Date.now() + 6 * 60 * 1000;
  while (Date.now() < deadline) {
    signal?.throwIfAborted();
    const status = await getSessionStatus(jobId, signal);
    if (status.status === 'ready') return;
    if (status.status === 'error') {
      throw new ApiError(status.error || 'The data provider could not supply this session.', 503);
    }
    await new Promise(resolve => setTimeout(resolve, 1500));
  }
  throw new ApiError('Loading is taking unusually long. Please try again later.', 504);
}
