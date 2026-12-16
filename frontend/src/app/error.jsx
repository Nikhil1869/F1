'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { reportClientError } from '@/lib/reportError';

/** Route-level error boundary: an honest message, a retry, and a report to the API log. */
export default function RouteError({ error, reset }) {
  useEffect(() => {
    reportClientError(error);
  }, [error]);

  return (
    <div role="alert" className="mx-auto max-w-xl px-5 py-16 text-center">
      <h1 className="text-2xl font-black uppercase tracking-tight mb-3" style={{ fontFamily: 'var(--font-titillium)' }}>
        This page hit a problem
      </h1>
      <p className="text-sm text-[#b4b4c8] mb-6">
        Something went wrong while showing this page. It has been reported. You can try again, or go back to the dashboard.
      </p>
      <div className="flex justify-center gap-3">
        <button type="button" onClick={() => reset()}
          className="rounded-md bg-[#e10600] px-5 py-2.5 text-sm font-semibold text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white">
          Try again
        </button>
        <Link href="/" className="rounded-md border border-white/20 px-5 py-2.5 text-sm font-semibold text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white">
          Dashboard
        </Link>
      </div>
    </div>
  );
}
