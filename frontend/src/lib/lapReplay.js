// The archive contains finish-line timing, not sampled car coordinates.
// Keep one clock and evaluate only the frame currently being viewed.
const STEP_MS = 500;

function upperBound(values, value, key) {
  let lo = 0;
  let hi = values.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (key(values[mid]) <= value) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export function buildLapReplay(data) {
  const { track, drivers, totalLaps, timingSource, mapSource } = data;
  const winner = Object.values(drivers).find((d) => d.position === 1);
  const finish = winner?.spans?.at(-1)?.[2];
  if (!Number.isInteger(totalLaps) || totalLaps < 1 || totalLaps > 100 ||
      !Number.isFinite(finish) || finish <= 0 || finish > 36000000 ||
      winner.spans.length !== totalLaps || !Array.isArray(track) || track.length < 3) {
    throw new Error('This replay has incomplete timing or map data.');
  }
  const distances = [0];
  for (let i = 1; i < track.length; i++) {
    distances.push(distances.at(-1) + Math.hypot(track[i][0] - track[i - 1][0], track[i][1] - track[i - 1][1]));
  }
  const length = distances.at(-1);
  if (!Number.isFinite(length) || length <= 0) throw new Error('Circuit outline unavailable.');
  const crossings = Array(totalLaps).fill(Infinity);
  for (const { spans } of Object.values(drivers)) {
    let previous = -1;
    for (const [n, start, end] of spans) {
      if (!Number.isInteger(n) || n < 1 || !Number.isFinite(start) || start < previous ||
          !Number.isFinite(end) || end <= start) throw new Error('Invalid lap timing.');
      previous = start;
      if (n <= totalLaps) crossings[n - 1] = Math.min(crossings[n - 1], end);
    }
  }
  const frames = [];
  let lap = 1;
  for (let tick = 0; tick < finish; tick += STEP_MS) {
    while (lap < totalLaps && tick >= crossings[lap - 1]) lap++;
    frames.push({ t: tick / 1000, lap });
  }
  frames.push({ t: finish / 1000, lap: totalLaps });
  return {
    eventName: data.name, drivers, totalLaps, frames, distances, track, length,
    dt: STEP_MS / 1000, timingOnly: true, totalChunks: 1, timingSource,
    dataNotes: [
      timingSource + ' · ' + mapSource + '.',
      'Each car advances uniformly between timed crossings. Locations and running order are estimates. Circuit layouts can differ by season.',
      'Long laps can include interruptions. Drivers disappear when no timed interval is available.',
      'Speed, gears and pedal inputs are unavailable in this mode. The finish uses the recorded classification.',
    ],
  };
}

export function sampleLapFrame(replay, index, timeSeconds) {
  const frame = replay.frames[index];
  if (!frame || !replay.timingOnly) return frame;
  const { distances, length, track } = replay;
  const time = Math.round((timeSeconds ?? frame.t) * 1000);
  const drivers = {};
  for (const [code, info] of Object.entries(replay.drivers)) {
    const spans = info.spans;
    const i = upperBound(spans, time, (row) => row[1]) - 1;
    if (i < 0) continue;
    const [lap, start, end] = spans[i];
    if (time > end) continue;
    const fraction = (time - start) / (end - start);
    const distance = length * fraction;
    const j = Math.min(track.length - 1, upperBound(distances, distance, (x) => x));
    const offset = (distance - distances[j - 1]) / (distances[j] - distances[j - 1] || 1);
    const [x, y] = track[j - 1];
    const previous = time === end ? spans[i] : spans[i - 1];
    drivers[code] = {
      x: x + (track[j][0] - x) * offset, y: y + (track[j][1] - y) * offset,
      dist: (lap - 1 + fraction) * length, lap,
      lastSeconds: previous ? (previous[2] - previous[1]) / 1000 : null,
      longInterval: end - start > 300000,
    };
  }
  return { ...frame, drivers };
}
