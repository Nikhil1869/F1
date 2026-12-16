'use client';

/**
 * Shows where a payload came from, using the backend's provenance model
 * (services/provenance.py). The label is always visible as text, so the
 * status never relies on colour alone.
 */
const TONE = {
  HISTORICAL: 'border-[#4cc38a]/50 text-[#8be0b5]',
  LIVE_PROVIDER: 'border-[#4cc38a]/50 text-[#8be0b5]',
  CACHED: 'border-[#6aa9ff]/50 text-[#a9cbff]',
  ESTIMATED: 'border-[#e0b04a]/50 text-[#f3d9a0]',
  SIMULATED: 'border-[#c58cff]/50 text-[#dcc0ff]',
  UNAVAILABLE: 'border-[#e10600]/50 text-[#ffb3b0]',
};

export function formatAge(seconds) {
  if (seconds == null) return null;
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} d ago`;
}

export function provenanceSummary(p) {
  if (!p) return '';
  const parts = [p.description];
  if (p.provider) parts.push(`Source: ${p.provider}.`);
  if (p.status === 'CACHED' && p.originalStatus) parts.push(`Originally: ${p.originalStatus.replace('_', ' ').toLowerCase()}.`);
  const age = formatAge(p.cacheAgeSeconds);
  if (age) parts.push(`Fetched ${age}.`);
  else if (p.retrievedAt) parts.push(`Fetched ${new Date(p.retrievedAt).toLocaleString()}.`);
  for (const note of p.notes || []) parts.push(note);
  return parts.filter(Boolean).join(' ');
}

export default function DataStatusBadge({ provenance, className = '' }) {
  if (!provenance?.status) return null;
  const age = provenance.status === 'CACHED' ? formatAge(provenance.cacheAgeSeconds) : null;
  const summary = provenanceSummary(provenance);
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${TONE[provenance.status] || TONE.CACHED} ${className}`}
      title={summary}
    >
      <span>{provenance.label || provenance.status}</span>
      {age && <span className="font-normal normal-case opacity-80">· {age}</span>}
      <span className="sr-only">. {summary}</span>
    </span>
  );
}
