import { describe, expect, it } from 'vitest';
import { clampFrame, fitTransform, frameForLap, framesFor, makeProjector, runningOrder, replayMarker } from '../replayMath';

describe('makeProjector', () => {
  it('flips Y so north (larger y) is drawn higher on the canvas', () => {
    const p = makeProjector(0);
    const [, southY] = p(0, 0);
    const [, northY] = p(0, 100);
    expect(northY).toBeLessThan(southY);
  });

  it('keeps left/right orientation (no horizontal mirroring)', () => {
    const [westX] = makeProjector(0)(-100, 0);
    const [eastX] = makeProjector(0)(100, 0);
    expect(eastX).toBeGreaterThan(westX);
  });

  it('applies the circuit rotation (90° turns east into north)', () => {
    const [x, y] = makeProjector(90)(100, 0);
    expect(x).toBeCloseTo(0, 6);
    expect(y).toBeCloseTo(-100, 6); // north = up on canvas
  });

  it('preserves the shape of a known layout (an L-shaped circuit is not mirrored)', () => {
    // Start → east 1000 m → north 500 m: a left-hand turn in map view.
    const p = makeProjector(0);
    const [a, b, c] = [p(0, 0), p(1000, 0), p(1000, 500)];
    const cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
    // In y-down canvas space a left turn has a negative cross product.
    expect(cross).toBeLessThan(0);
  });
});

describe('fitTransform', () => {
  it('fits points inside the box with padding', () => {
    const t = fitTransform([[0, 0], [1000, 500]], 800, 600, 40);
    const px = (x) => x * t.scale + t.offX;
    expect(px(0)).toBeGreaterThanOrEqual(40);
    expect(px(1000)).toBeLessThanOrEqual(760);
  });
});

describe('runningOrder', () => {
  it('orders by cumulative distance across lap boundaries and lists retired cars last', () => {
    const order = runningOrder({
      AAA: { dist: 5100, lap: 2 },
      BBB: { dist: 4950, lap: 1 },
      OUT: { dist: 9000, lap: 2, retired: true },
      CCC: { dist: 5200, lap: 2 },
    });
    expect(order.map((r) => r.code)).toEqual(['CCC', 'AAA', 'BBB', 'OUT']);
  });
});

describe('seeking helpers', () => {
  const frames = [{ lap: 1 }, { lap: 1 }, { lap: 2 }, { lap: 2 }, { lap: 3 }];
  it('finds the first frame of a lap and clamps out-of-range seeks', () => {
    expect(frameForLap(frames, 2)).toBe(2);
    expect(frameForLap(frames, 9)).toBe(4);
    expect(clampFrame(-3, 5)).toBe(0);
    expect(clampFrame(99, 5)).toBe(4);
    expect(clampFrame(2, 0)).toBe(0);
  });
  it('converts seconds into frames for the replay sample interval', () => {
    expect(framesFor(5, 2.5)).toBe(2);
    expect(framesFor(1, 0.5)).toBe(2);
  });
});

it('uses the published finish only at the end, including missing late samples', () => {
  const cars = { TSU: { dist: 120 }, VER: { dist: 110 } };
  const info = { VER: { position: 1 }, PER: { position: 2 }, TSU: { position: 11 } };
  expect(runningOrder(cars, info)[0].code).toBe('TSU');
  expect(runningOrder(cars, info, true).map((d) => d.code)).toEqual(['VER', 'PER', 'TSU']);
});


describe('replayMarker', () => {
  it('moves the marker between recorded samples without changing source positions', () => {
    const a = { x: 10, y: 20, lap: 2 };
    const b = { x: 20, y: 40, lap: 2 };
    expect(replayMarker(a, b, 0.25)).toEqual({ x: 12.5, y: 25 });
    expect(a).toEqual({ x: 10, y: 20, lap: 2 });
  });

  it('holds position across pit entry, retirement, and unavailable data', () => {
    const sample = { x: 10, y: 20 };
    expect(replayMarker(sample, { x: 20, y: 40, inPit: true }, 0.5)).toBe(sample);
    expect(replayMarker(sample, { x: 20, y: 40, retired: true }, 0.5)).toBe(sample);
    expect(replayMarker(sample, null, 0.5)).toBe(sample);
  });
});
