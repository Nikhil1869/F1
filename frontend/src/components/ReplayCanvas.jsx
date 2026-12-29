'use client';

import { useEffect, useEffectEvent, useRef } from 'react';
import { useReducedMotion } from 'framer-motion';
import { sampleLapFrame } from '@/lib/lapReplay';
import { fitTransform, makeProjector, replayMarker } from '@/lib/replayMath';

function drawPolyline(ctx, points) {
  if (points.length < 2) return;
  ctx.beginPath();
  ctx.moveTo(...points[0]);
  for (let i = 1; i < points.length; i++) ctx.lineTo(...points[i]);
  ctx.stroke();
}

function buildTrack(canvas, track, drsZones, rotation) {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!width || !height || !track?.length) return null;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const pixelWidth = Math.round(width * dpr);
  const pixelHeight = Math.round(height * dpr);
  if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
  if (canvas.height !== pixelHeight) canvas.height = pixelHeight;

  const background = document.createElement('canvas');
  background.width = pixelWidth;
  background.height = pixelHeight;
  const ctx = background.getContext('2d');
  if (!ctx) return null;
  const project = makeProjector(rotation);
  const points = track.map(([x, y]) => project(x, y));
  const { scale, offX, offY } = fitTransform(points, width, height, Math.min(40, width / 8, height / 8));
  const toCanvas = (x, y) => {
    const [px, py] = project(x, y);
    return [px * scale + offX, py * scale + offY];
  };

  ctx.scale(dpr, dpr);
  ctx.lineWidth = 10;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.strokeStyle = 'rgba(255,255,255,0.12)';
  drawPolyline(ctx, points.map(([x, y]) => [x * scale + offX, y * scale + offY]));
  ctx.strokeStyle = 'rgba(0,210,255,0.15)';
  for (const zone of drsZones || []) drawPolyline(ctx, zone.map(([x, y]) => toCanvas(x, y)));
  return { background, toCanvas, width, height, dpr };
}

export default function ReplayCanvas({
  replay, frameIndex, playhead, playing, speed, onFrame, selectedDriver, label,
}) {
  const canvasRef = useRef(null);
  const stage = useRef(null);
  const rendered = useRef(null);
  const reduceMotion = useReducedMotion();
  const { track, drsZones, frames, dt = 0.5 } = replay;
  const rotation = replay.sessionInfo?.rotation;

  const paint = useEffectEvent((position) => {
    if (!stage.current || !frames.length) return;
    if (rendered.current === position) return;
    const { ctx, background, toCanvas, width, height, dpr } = stage.current;
    const index = Math.floor(position);
    const fraction = position - index;
    const next = frames[index + 1];
    const time = next && replay.timingOnly
      ? frames[index].t + (next.t - frames[index].t) * fraction
      : undefined;
    const frame = sampleLapFrame(replay, index, time);
    if (!frame) return;
    rendered.current = position;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.drawImage(background, 0, 0, width, height);
    const drivers = frame.drivers || {};
    const codes = Object.keys(drivers).filter((code) => code !== selectedDriver);
    if (selectedDriver && drivers[selectedDriver]) codes.push(selectedDriver);

    const labels = [];
    ctx.textAlign = 'center';
    ctx.font = '600 9px Outfit, sans-serif';
    for (const code of codes) {
      const sample = drivers[code];
      if (sample.retired) continue;
      const point = replayMarker(sample, replay.timingOnly ? null : next?.drivers?.[code], fraction);
      const [cx, cy] = toCanvas(point.x, point.y);
      const selected = code === selectedDriver;
      const radius = selected ? 7 : 5;
      const color = replay.drivers?.[code]?.teamColor || '#fff';

      ctx.beginPath();
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      if (selected) {
        ctx.strokeStyle = '#fff';
        ctx.lineWidth = 2;
        ctx.stroke();
      }

      if (!selected && labels.some(([x, y]) => Math.abs(cx - x) < 24 && Math.abs(cy - y) < 11)) continue;
      labels.push([cx, cy]);
      ctx.fillStyle = '#fff';
      ctx.fillText(code, cx, cy - radius - 4);
    }

    if (frame.safety_car) {
      const car = frame.safety_car;
      const [x, y] = toCanvas(car.x, car.y);
      ctx.globalAlpha = car.alpha ?? 1;
      ctx.beginPath();
      ctx.arc(x, y, 8, 0, Math.PI * 2);
      ctx.fillStyle = '#ffc906';
      ctx.fill();
      ctx.font = 'bold 8px Outfit, sans-serif';
      ctx.fillStyle = '#000';
      ctx.fillText('SC', x, y + 3);
      ctx.globalAlpha = 1;
    }
  });

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (!ctx) return undefined;
    const resize = () => {
      const map = buildTrack(canvas, track, drsZones, rotation);
      stage.current = map ? { ...map, ctx } : null;
      rendered.current = null;
      paint(playhead.current);
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    window.addEventListener('resize', resize);
    return () => {
      window.removeEventListener('resize', resize);
      observer.disconnect();
      stage.current = null;
    };
  }, [track, drsZones, rotation, playhead]);

  useEffect(() => {
    rendered.current = null;
    if (!playing) paint(playhead.current);
  }, [selectedDriver, playing, frameIndex, playhead, replay]);

  useEffect(() => {
    if (!playing) return undefined;
    let id;
    let previousTime;
    let reportedFrame = Math.floor(playhead.current);
    const last = frames.length - 1;
    const tick = (now) => {
      const elapsed = previousTime === undefined ? 0 : Math.min(now - previousTime, 100);
      previousTime = now;
      playhead.current = Math.min(last, playhead.current + elapsed * speed / (dt * 1000));
      const frame = Math.floor(playhead.current);
      paint(reduceMotion ? frame : playhead.current);
      if (frame !== reportedFrame) {
        reportedFrame = frame;
        onFrame(frame);
      }
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => { if (id !== undefined) cancelAnimationFrame(id); };
  }, [playing, speed, dt, frames.length, reduceMotion, onFrame, playhead]);

  return <canvas ref={canvasRef} className="absolute inset-0 w-full h-full" role="img" aria-label={label} />;
}
