'use client';

import { useEffect, useState } from 'react';

export default function StartupNotice() {
  const [waiting, setWaiting] = useState(false);
  useEffect(() => {
    const update = (event) => setWaiting(event.detail > 0);
    window.addEventListener('f1:api-wait', update);
    return () => window.removeEventListener('f1:api-wait', update);
  }, []);
  return waiting ? (
    <div role="status" className="fixed inset-x-4 bottom-5 z-[70] mx-auto max-w-lg rounded-lg border border-cyan-800 bg-slate-950 px-4 py-3 text-sm text-cyan-100">
      Still loading. The server may be waking up after inactivity. This can take about a minute.
    </div>
  ) : null;
}
