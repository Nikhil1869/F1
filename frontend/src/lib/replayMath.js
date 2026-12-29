/**
 * Pure replay helpers (unit-tested in replayMath.test.js).
 */

/**
 * FastF1 X/Y use a y-up coordinate system and each circuit has a preferred
 * rotation for its usual map orientation. Canvas is y-down, so rotate first
 * and then flip Y. Without the flip, circuits are drawn mirrored.
 */
export function makeProjector(rotationDeg) {
  const r = ((rotationDeg || 0) * Math.PI) / 180;
  const cos = Math.cos(r);
  const sin = Math.sin(r);
  return (x, y) => [x * cos - y * sin, -(x * sin + y * cos)];
}

/** Scale/offset that fits projected points into a width×height box with padding. */
export function fitTransform(points, width, height, pad = 40) {
  let minX = Infinity; let maxX = -Infinity; let minY = Infinity; let maxY = -Infinity;
  for (const [x, y] of points) {
    if (x < minX) minX = x; if (x > maxX) maxX = x;
    if (y < minY) minY = y; if (y > maxY) maxY = y;
  }
  const spanX = Math.max(maxX - minX, 1);
  const spanY = Math.max(maxY - minY, 1);
  const scale = Math.min((width - 2 * pad) / spanX, (height - 2 * pad) / spanY);
  return {
    scale,
    offX: (width - spanX * scale) / 2 - minX * scale,
    offY: (height - spanY * scale) / 2 - minY * scale,
  };
}

/**
 * Running order for one frame: cars still racing by cumulative distance
 * (lap breaks ties), then retired cars ("OUT") by how far they got.
 */
export function runningOrder(frameDrivers = {}, driverInfo = {}, classified = false) {
  const rows = Object.entries(frameDrivers).map(([code, d]) => ({ code, ...d, info: driverInfo[code] }));
  if (classified) {
    return Object.entries(driverInfo)
      .filter(([, info]) => Number.isInteger(info.position) && info.position > 0)
      .map(([code, info]) => ({ code, ...frameDrivers[code], info }))
      .sort((a, b) => a.info.position - b.info.position);
  }
  const byProgress = (a, b) => (b.dist - a.dist) || (b.lap - a.lap) ||
    ((a.info?.grid ?? Infinity) - (b.info?.grid ?? Infinity)) || a.code.localeCompare(b.code);
  const racing = rows.filter((r) => !r.retired).sort(byProgress);
  const out = rows.filter((r) => r.retired).sort(byProgress);
  return [...racing, ...out];
}

export function clampFrame(index, total) {
  if (!total) return 0;
  return Math.min(Math.max(0, Math.round(index)), total - 1);
}

/** Number of frames that cover `seconds` of race time. */
export function framesFor(seconds, dt = 0.5) {
  return Math.max(1, Math.round(seconds / (dt || 0.5)));
}

/** First frame index on or after the start of `lap` (for lap seeking). */
export function frameForLap(frames = [], lap) {
  const idx = frames.findIndex((f) => (f.lap || 1) >= lap);
  return idx === -1 ? Math.max(0, frames.length - 1) : idx;
}


// Interpolate the displayed marker only. Timing, order and classifications
// use the stored source samples. Do not draw across pit or retirement changes.
export function replayMarker(sample, next, fraction) {
  if (!next || !fraction || next.retired || Boolean(sample.inPit) !== Boolean(next.inPit) ||
      !Number.isFinite(next.x) || !Number.isFinite(next.y)) return sample;
  return {
    x: sample.x + (next.x - sample.x) * fraction,
    y: sample.y + (next.y - sample.y) * fraction,
  };
}
