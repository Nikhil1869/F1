// Traverse every half-second tick offline, including the exact final crossing.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { buildLapReplay, sampleLapFrame } from '../src/lib/lapReplay.js';

async function read(name) {
  const file = process.env.F1LAB_PRECOMPUTED_DIR
    ? join(process.env.F1LAB_PRECOMPUTED_DIR, 'lap_replays', `${name}.json`)
    : new URL(`../../precomputed/lap_replays/${name}.json`, import.meta.url);
  return JSON.parse(await readFile(file, 'utf8'));
}

let races = 0;
let laps = 0;
let samples = 0;
for (let year = 2014; year <= 2026; year++) {
  for (const event of await read(year)) {
    const key = year + '-' + event.round;
    const replay = buildLapReplay(await read(key));
    const visited = new Set();
    for (let i = 0; i < replay.frames.length; i++) {
      const frame = sampleLapFrame(replay, i);
      visited.add(frame.lap);
      const cars = Object.values(frame.drivers);
      if (!cars.length || cars.some((car) => !Number.isFinite(car.x + car.y + car.dist))) {
        throw new Error('Invalid frame ' + i + ' for ' + key);
      }
    }
    assert.equal(visited.size, event.totalLaps, key);
    samples += replay.frames.length;
    laps += visited.size;
    races++;
  }
}
assert.equal(races, 275);
assert.equal(laps, 16500);
console.log({ races, laps, samples });
