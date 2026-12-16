'use client';

import { useEffect, useState } from 'react';
import { describeError } from '@/lib/errors';

const box = 'rounded-lg border px-4 py-3 text-sm';

/** Accessible loading message. Pair with skeletons where a layout is known. */
export function LoadingState({ label = 'Loading…', children }) {
  return (
    <div role="status" aria-live="polite" className="mb-4">
      <span className="sr-only">{label}</span>
      {children || <p className="text-sm text-[#9a9ab0]" aria-hidden="true">{label}</p>}
    </div>
  );
}

/** Retry button that waits out a Retry-After window before enabling. */
export function RetryButton({ onRetry, retryAfter = null, label = 'Try again' }) {
  const [remaining, setRemaining] = useState(retryAfter || 0);

  useEffect(() => {
    if (!retryAfter) return undefined;
    const started = Date.now();
    const timer = setInterval(() => {
      const left = Math.max(0, retryAfter - Math.floor((Date.now() - started) / 1000));
      setRemaining(left);
      if (left === 0) clearInterval(timer);
    }, 1000);
    return () => clearInterval(timer);
  }, [retryAfter]);

  const waiting = remaining > 0;
  return (
    <button
      type="button"
      onClick={onRetry}
      disabled={waiting}
      className="mt-3 inline-flex min-h-[40px] items-center rounded-md border border-white/20 px-4 text-xs font-bold uppercase tracking-wider text-white hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-50"
    >
      {waiting ? `${label} in ${remaining}s` : label}
    </button>
  );
}

/** Notice for provider outages (HTTP 502/503). */
export function ProviderOutageNotice({ title, message, hint, onRetry, retryAfter }) {
  return (
    <div role="alert" className={`${box} border-[#e0b04a]/50 bg-[#e0b04a]/10 text-[#f3d9a0]`}>
      <p className="font-semibold text-white">{title}</p>
      {message && <p className="mt-1">{message}</p>}
      {hint && <p className="mt-1 text-xs opacity-80">{hint}</p>}
      {onRetry && <RetryButton onRetry={onRetry} retryAfter={retryAfter} />}
    </div>
  );
}

/** Notice for a valid request with no data (404) — not an error in our code. */
export function DataUnavailableNotice({ title = 'No data for this selection', message, hint }) {
  return (
    <div role="status" className={`${box} border-white/15 bg-white/[0.03] text-[#d0d0dc]`}>
      <p className="font-semibold text-white">{title}</p>
      {message && <p className="mt-1">{message}</p>}
      {hint && <p className="mt-1 text-xs text-[#9a9ab0]">{hint}</p>}
    </div>
  );
}

/**
 * Render any API error consistently. Status-specific copy lives in
 * lib/errors.js; this component only chooses the presentation.
 */
export function ErrorState({ error, onRetry }) {
  const info = describeError(error);
  if (!info) return null;
  if (info.kind === 'provider') {
    return <ProviderOutageNotice title={info.title} message={info.message} hint={info.hint}
      onRetry={info.retry ? onRetry : undefined} retryAfter={info.retryAfter} />;
  }
  if (info.kind === 'not-found') {
    return <DataUnavailableNotice title={info.title} message={info.message} hint={info.hint} />;
  }
  return (
    <div role="alert" className={`${box} border-[#e10600]/50 bg-[#e10600]/10 text-[#ffb3b0]`}>
      <p className="font-semibold text-white">{info.title}</p>
      {info.message && <p className="mt-1">{info.message}</p>}
      {info.hint && <p className="mt-1 text-xs opacity-80">{info.hint}</p>}
      {info.retry && onRetry && <RetryButton onRetry={onRetry} retryAfter={info.retryAfter} />}
    </div>
  );
}

/** Empty state for lists that legitimately have nothing to show yet. */
export function EmptyState({ title, message, action }) {
  return (
    <div role="status" className="rounded-lg border border-dashed border-white/15 px-4 py-6 text-center">
      <p className="font-semibold text-white">{title}</p>
      {message && <p className="mt-1 text-sm text-[#9a9ab0]">{message}</p>}
      {action}
    </div>
  );
}

/**
 * Convenience wrapper: loading → error → empty → children.
 * `isEmpty(data)` decides whether a successful response has nothing to show.
 */
export function AsyncBoundary({ loading, error, data, onRetry, isEmpty, empty, loadingLabel, skeleton, children }) {
  if (loading) return <LoadingState label={loadingLabel}>{skeleton}</LoadingState>;
  if (error) return <ErrorState error={error} onRetry={onRetry} />;
  if (data == null) return null;
  if (isEmpty && isEmpty(data)) return empty || <EmptyState title="Nothing to show yet" />;
  return children(data);
}
