'use client';

import { useEffect, useState } from 'react';

export default function StartupNotice() {
  const [waiting, setWaiting] = useState(false);
  useEffect(() => {
    const slow = () => setWaiting(true);
    const done = () => setWaiting(false);
    window.addEventListener('api-slow', slow);
    window.addEventListener('api-response', done);
    return () => {
      window.removeEventListener('api-slow', slow);
      window.removeEventListener('api-response', done);
    };
  }, []);
  return waiting ? (
    <div role="status" className="fixed inset-x-4 bottom-5 z-[70] mx-auto max-w-lg rounded-lg border border-cyan-800 bg-slate-950 px-4 py-3 text-sm text-cyan-100">
      Still loading. The server may be waking up after inactivity. This can take about a minute.
    </div>
  ) : null;
}
