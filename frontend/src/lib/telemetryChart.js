/**
 * Turn the aligned telemetry response into chart rows.
 * Nulls are preserved (charts draw gaps), never replaced with 0.
 */
export const CHANNELS = [
  { key: 'speed', label: 'Speed', unit: 'km/h', step: false },
  { key: 'throttle', label: 'Throttle', unit: '%', step: false },
  { key: 'brake', label: 'Brake', unit: 'on/off', step: true },
  { key: 'gear', label: 'Gear', unit: '', step: true },
  { key: 'rpm', label: 'RPM', unit: 'rpm', step: false },
];

export function buildRows(data) {
  if (!data?.distance?.length) return [];
  const a = data.drivers?.[data.reference] || {};
  const b = data.drivers?.[data.compare] || {};
  return data.distance.map((dist, i) => {
    const row = { dist, delta: data.delta?.[i] ?? null };
    for (const { key } of CHANNELS) {
      row[`a_${key}`] = a[key]?.[i] ?? null;
      row[`b_${key}`] = b[key]?.[i] ?? null;
    }
    return row;
  });
}

/** Has this channel any measured value for either driver? (RPM can be absent.) */
export function hasChannel(rows, key) {
  return rows.some((r) => r[`a_${key}`] != null || r[`b_${key}`] != null);
}

/** Short text summary for screen readers. */
export function describeComparison(data) {
  if (!data) return '';
  const ref = data.laps?.[data.reference];
  const cmp = data.laps?.[data.compare];
  const lastDelta = [...(data.delta || [])].reverse().find((v) => v != null);
  const parts = [`Comparing ${data.reference} lap ${ref?.lap} and ${data.compare} lap ${cmp?.lap} in ${data.session}.`];
  if (ref?.lapTimeFormatted && cmp?.lapTimeFormatted) {
    parts.push(`Lap times ${ref.lapTimeFormatted} and ${cmp.lapTimeFormatted}.`);
  }
  if (lastDelta != null) {
    parts.push(lastDelta > 0
      ? `${data.compare} finishes the measured distance ${lastDelta.toFixed(3)} seconds behind.`
      : `${data.compare} finishes the measured distance ${Math.abs(lastDelta).toFixed(3)} seconds ahead.`);
  }
  return parts.join(' ');
}
