'use client';

import { useEffect } from 'react';
import { reportClientError } from '@/lib/reportError';

/** Last-resort boundary when the root layout itself fails. Plain markup, no app styles. */
export default function GlobalError({ error, reset }) {
  useEffect(() => {
    reportClientError(error, { boundary: 'global' });
  }, [error]);

  return (
    <html lang="en">
      <body style={{ background: '#0b0b12', color: '#fff', fontFamily: 'system-ui, sans-serif', padding: '4rem 1.5rem', textAlign: 'center' }}>
        <h1>F1 Data Lab hit a problem</h1>
        <p>The page could not be displayed. It has been reported.</p>
        <button type="button" onClick={() => reset()} style={{ padding: '0.6rem 1.2rem', marginTop: '1rem' }}>Try again</button>
      </body>
    </html>
  );
}
