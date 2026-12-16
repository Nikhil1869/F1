import { describe, expect, it } from 'vitest';
import { buildLapReplay, sampleLapFrame } from '../lapReplay';
import { runningOrder } from '../replayMath';

const data = {
  name: 'Test GP', totalLaps: 2, track: [[0, 0], [10, 0], [0, 0]],
  drivers: {
    ONE: { position: 1, grid: 2, spans: [[1, 0, 2000], [2, 2000, 4123]] },
    TWO: { position: 2, grid: 1, spans: [[1, 0, 1500], [2, 2500, 4500]] },
    DNS: { position: null, spans: [] },
  },
};

describe('lap timing replays', () => {
  it('uses grid order for tied distances and reports only available timing', () => {
    const replay = buildLapReplay(data);
    const start = sampleLapFrame(replay, 0);
    expect(runningOrder(start.drivers, replay.drivers).map((d) => d.code)).toEqual(['TWO', 'ONE']);
    const mid = sampleLapFrame(replay, 1);
    expect(mid.drivers.ONE).toMatchObject({ x: 5, y: 0, lap: 1, lastSeconds: null });
    expect(mid.drivers.ONE).not.toHaveProperty('speed');
    expect(sampleLapFrame(replay, 3).lap).toBe(2);
    const crossing = sampleLapFrame(replay, 4);
    expect(crossing.drivers.ONE.lastSeconds).toBe(2);
    expect(crossing.drivers.TWO).toBeUndefined();
    expect(sampleLapFrame(replay, 5).drivers.TWO.lap).toBe(2);
  });

  it('lands exactly on the measured finish even between ticks', () => {
    const replay = buildLapReplay(data);
    const last = sampleLapFrame(replay, replay.frames.length - 1);
    expect(last.t).toBe(4.123);
    expect(last.drivers.ONE).toMatchObject({ dist: 40, lastSeconds: 2.123, x: 0 });
    expect(runningOrder(last.drivers, replay.drivers, true)[0].code).toBe('ONE');
  });

  it('handles one-lap races and flags unusually long intervals', () => {
    const replay = buildLapReplay({ ...data, totalLaps: 1, drivers: {
      A: { position: 1, spans: [[1, 0, 321000]] },
    } });
    expect(sampleLapFrame(replay, 0).drivers.A.longInterval).toBe(true);
    expect(replay.frames.at(-1)).toEqual({ t: 321, lap: 1 });
  });

  it('rejects incomplete races and preserves original telemetry frames', () => {
    expect(() => buildLapReplay({ ...data, totalLaps: 3 })).toThrow();
    expect(() => buildLapReplay({ ...data, track: [[0, 0], [0, 0], [0, 0]] })).toThrow();
    const frame = { drivers: { A: { speed: 273 } } };
    expect(sampleLapFrame({ frames: [frame] }, 0)).toBe(frame);
  });
});
