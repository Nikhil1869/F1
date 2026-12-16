/**
 * Send a frontend runtime error to the API's log (POST /api/client-errors).
 * Best effort: never throws, sends at most 5 reports per page load, and
 * only the message, page path and a short stack — no user input.
 */
let sent = 0;

export function reportClientError(error, extra = {}) {
  if (typeof window === 'undefined' || sent >= 5) return;
  sent += 1;
  try {
    const body = JSON.stringify({
      page: window.location.pathname,
      message: String(error?.message || error || 'Unknown error').slice(0, 500),
      stack: String(error?.stack || '').slice(0, 2000),
      digest: error?.digest ? String(error.digest).slice(0, 64) : undefined,
      ...extra,
    });
    fetch('/api/client-errors', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
      keepalive: true,
    }).catch(() => {});
  } catch {
    // reporting must never break the page
  }
}

export function _resetReportCounter() {
  sent = 0;
}
