/**
 * One place that turns API failures into consistent, human copy.
 * Every page uses describeError() through <ErrorState>, so the same HTTP
 * status always reads the same way.
 */

export const ERROR_COPY = {
  0: { kind: 'network', title: 'Can’t reach the server', hint: 'Check your connection, then try again.', retry: true },
  400: { kind: 'invalid', title: 'That selection isn’t valid', hint: 'Adjust the options and try again.', retry: false },
  401: { kind: 'auth', title: 'Sign in required', hint: 'This feature needs an account. Race data does not.', retry: false },
  403: { kind: 'forbidden', title: 'Not allowed', hint: 'You don’t have access to this.', retry: false },
  404: { kind: 'not-found', title: 'No data for this selection', hint: 'Try a different race, session or driver.', retry: false },
  409: { kind: 'not-ready', title: 'Data is still loading', hint: 'The session is being prepared. Try again in a moment.', retry: true },
  429: { kind: 'rate-limited', title: 'Too many requests', hint: 'Please wait before trying again.', retry: true },
  500: { kind: 'server', title: 'Something went wrong on our side', hint: 'Try again. If it keeps happening, report it.', retry: true },
  502: { kind: 'provider', title: 'The data provider didn’t respond', hint: 'This is usually temporary.', retry: true },
  503: { kind: 'provider', title: 'Data provider unavailable', hint: 'Race data couldn’t be fetched right now. Nothing was saved, so retrying later will work once the provider is back.', retry: true },
  504: { kind: 'timeout', title: 'That took too long', hint: 'Try again.', retry: true },
};

/** Normalise any thrown value into { status, title, message, hint, retry, retryAfter, kind }. */
export function describeError(error) {
  if (!error) return null;
  if (typeof error === 'string') {
    // Client-side validation messages: show as-is, no retry.
    return { status: null, kind: 'message', title: error, message: null, hint: null, retry: false, retryAfter: null };
  }
  if (error.body?.modelAvailable === false) {
    return {
      status: error.status ?? 503, kind: 'model', title: 'Prediction model not available yet',
      message: error.message || null,
      hint: 'Predictions appear once a model has been trained and evaluated offline. Race data pages are unaffected.',
      retry: false, retryAfter: null,
    };
  }
  const status = typeof error.status === 'number' ? error.status : 0;
  const copy = ERROR_COPY[status] || (status >= 500 ? ERROR_COPY[500] : ERROR_COPY[400]);
  const message = typeof error.message === 'string' && error.message ? error.message : copy.title;
  return {
    status,
    kind: copy.kind,
    title: copy.title,
    message: message === copy.title ? null : message,
    hint: copy.hint,
    retry: copy.retry,
    retryAfter: Number.isFinite(error.retryAfter) ? error.retryAfter : null,
  };
}

/** Parse a Retry-After header (seconds or HTTP date) into seconds, or null. */
export function parseRetryAfter(value, now = Date.now()) {
  if (value == null || value === '') return null;
  const seconds = Number(value);
  if (Number.isFinite(seconds)) return Math.max(0, Math.round(seconds));
  const date = Date.parse(value);
  return Number.isNaN(date) ? null : Math.max(0, Math.round((date - now) / 1000));
}
