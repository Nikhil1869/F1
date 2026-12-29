import { useApi } from './useApi';
import { ApiError, startSessionLoad, waitForSession } from '@/lib/api';

/**
 * Start a background FastF1 load and poll until it is ready.
 *
 * Returns loading, readiness, error details and a retry callback. The backend cannot report fine-grained
 * progress for a FastF1 download, so callers should show an indeterminate
 * indicator rather than a fake percentage.
 *
 * State is keyed by the request so a stale result from a previous
 * year/round can never be shown for the current one, and no state is set
 * synchronously inside the effect.
 */
export function useSessionLoader(year, round, session = 'R', full = false) {
  const key = year && round ? `${year}-${round}-${session}-${full ? 'full' : 'light'}` : null;
  const { data, loading, error, retry } = useApi(key, async (signal) => {
    const { res, body } = await startSessionLoad(year, round, session, full, signal);
    if (!res.ok) throw new ApiError(body?.error || `Could not start loading (HTTP ${res.status}).`, res.status, body);
    await waitForSession(body.job_id, signal);
    return true;
  });
  return { loading, ready: data === true, error: error?.message || null, issue: error, retry };
}
