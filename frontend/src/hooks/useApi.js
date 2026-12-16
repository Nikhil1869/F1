import { useCallback, useEffect, useState } from 'react';

/**
 * Fetch data for a request key and expose { data, error, loading, retry }.
 *
 * - `key` identifies the request (e.g. "telemetry|2024|5|Q|VER|LEC");
 *   pass null to skip fetching (e.g. while a selection is incomplete).
 * - Results are stored with their key, so a slow response for an old
 *   selection can never overwrite the current one.
 * - No state is set synchronously inside the effect (React 19 rule).
 */
export function useApi(key, fetcher) {
  const [result, setResult] = useState({ key: null, data: null, error: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (key == null) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    Promise.resolve()
      .then(() => fetcher(signal))
      .then((data) => !signal.aborted && setResult({ key, data, error: null, attempt }))
      .catch((error) => !signal.aborted && setResult({ key, data: null, error, attempt }));
    return () => {
      controller.abort();
    };
    // fetcher identity is intentionally ignored: `key` describes the request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, attempt]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  const current = result.key === key && result.attempt === attempt;
  return {
    data: current ? result.data : null,
    error: current ? result.error : null,
    loading: key != null && !current,
    retry,
  };
}
