'use client';

import Link from 'next/link';
import { useApi } from '@/hooks/useApi';
import { ErrorState, LoadingState } from '@/components/ui/AsyncState';

import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { fetchJSON, getReplayChunk, getReplaySessions } from '@/lib/api';
import { buildLapReplay, sampleLapFrame } from '@/lib/lapReplay';
import { seasonOptions } from '@/lib/constants';
import { clampFrame, framesFor, frameForLap, makeProjector, runningOrder } from '@/lib/replayMath';
import { Select } from '@/components/ui/Button';

const SAMPLE_RATE = 5;
const MAX_PREPARE_MS = 8 * 60 * 1000;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));


/**
 * Poll chunk 0 until the server has prepared the replay (HTTP 202 while
 * preparing). Returns the first chunk, or null if the request became stale.
 */
async function waitForFirstChunk(year, round, retry, isStale, onProgress, signal) {
  const started = Date.now();
  let first = await getReplayChunk({ year, round, chunk: 0, sampleRate: SAMPLE_RATE, signal, retry });
  while (first.pending) {
    if (isStale()) return null;
    const elapsed = Date.now() - started;
    if (elapsed > MAX_PREPARE_MS) {
      throw new Error('Preparing this replay is taking too long. Please try again later.');
    }
    onProgress(`${first.message || 'Preparing telemetry…'} (${Math.round(elapsed / 1000)}s)`);
    await sleep(first.retryAfterMs || 3000);
    if (isStale()) return null;
    first = await getReplayChunk({ year, round, chunk: 0, sampleRate: SAMPLE_RATE, signal });
  }
  return isStale() ? null : first;
}

export default function ReplayPage() {
  const [year, setYear] = useState(2024);
  const races = useApi(`replay-races|${year}`, (signal) => getReplaySessions(year, signal));
  const events = races.data?.events || [];
  const account = useApi('replay-user', (signal) => fetchJSON('/api/auth/me', { signal }));
  const [revision, setRevision] = useState(0);
  const saved = useApi(account.data?.authenticated ? `saved|${revision}` : null,
    (signal) => fetchJSON('/api/replays/list', { signal }));
  const [saveError, setSaveError] = useState('');
  const [saving, setSaving] = useState(false);
  const toggleSaved = async (name, id) => {
    if (saving) return;
    setSaving(true);
    setSaveError('');
    try {
      if (id) await fetchJSON(`/api/replays/delete/${id}`, { method: 'DELETE' });
      else await fetchJSON('/api/replays/save', { method: 'POST', body: JSON.stringify({ year, eventName: name }) });
      setRevision((n) => n + 1);
    } catch (error) {
      setSaveError(error.message);
    } finally {
      setSaving(false);
    }
  };
  const [requestTelemetry, setRequestTelemetry] = useState(false);
  const [modalOpen, setModalOpen] = useState(true);
  const [replayData, setReplayData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [loadingText, setLoadingText] = useState('Loading race data...');
  const [loadError, setLoadError] = useState(null);
  const [chunksLoaded, setChunksLoaded] = useState({ loaded: 0, total: 0 });
  const loadToken = useRef(0);
  const active = useRef(null);
  const [selectedRound, setSelectedRound] = useState(null);

  // Playback state
  const [frameIdx, setFrameIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1.0);
  const [selectedDriver, setSelectedDriver] = useState('');
  const playRef = useRef(null);
  const canvasRef = useRef(null);

  // Invalidate outstanding work when navigating away during replay preparation.
  useEffect(() => () => { active.current?.abort(); loadToken.current += 1; }, []);

  /**
   * Replays are prepared asynchronously on the server: poll chunk 0 (HTTP
   * 202 while preparing), show the race as soon as the first chunk arrives,
   * then stream the remaining chunks in the background.
   */
  const selectRace = async (round, retry = false, timing = false) => {
    active.current?.abort();
    active.current = new AbortController();
    const { signal } = active.current;
    setSelectedRound(round);
    let received = false;
    setSelectedDriver('');
    const token = ++loadToken.current;
    const stale = () => token !== loadToken.current;
    setModalOpen(false);
    setLoadError(null);
    setLoading(true);
    setPlaying(false);
    setLoadingText(timing ? 'Loading lap timing…' : 'Preparing telemetry…');
    try {
      const first = timing
        ? buildLapReplay(await fetchJSON(`/api/replay/laps?year=${year}&round=${round}`, { signal }))
        : await waitForFirstChunk(year, round, retry, stale, setLoadingText, signal);
      if (!first) return;
      if (stale()) return;
      if (!first.frames?.length) throw new Error('No telemetry frames available for this session.');
      received = true;
      let frames = first.frames;
      setReplayData({ ...first, frames });
      setFrameIdx(0);
      setSpeed(timing ? 10 : 1);
      setChunksLoaded({ loaded: 1, total: first.totalChunks || 1 });
      setLoading(false);

      for (let chunk = 1; chunk < (first.totalChunks || 1); chunk += 1) {
        const next = await getReplayChunk({ year, round, chunk, sampleRate: SAMPLE_RATE, signal });
        if (stale()) return;
        if (!next.frames?.length || (next.startFrame != null && next.startFrame !== frames.length)) {
          throw new Error('Missing replay segment.');
        }
        frames = frames.concat(next.frames);
        const snapshot = frames;
        setReplayData((prev) => (prev ? { ...prev, frames: snapshot } : prev));
        setChunksLoaded({ loaded: chunk + 1, total: first.totalChunks });
      }
    } catch (e) {
      if (stale()) return;
      setLoadError(e);
      setRequestTelemetry(false);
      if (!received) {
        setReplayData(null);
        setModalOpen(true);
      }
      setLoading(false);
    }
  };

  const frame = useMemo(() => replayData ? sampleLapFrame(replayData, frameIdx) : null,
    [replayData, frameIdx]);

  // Canvas drawing
  const drawFrame = useCallback(() => {
    if (!replayData || !canvasRef.current) return;
    const canvas = canvasRef.current;
    const ctx = canvas.getContext('2d');
    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, rect.width, rect.height);

    const rawTrack = replayData.track || [];
    if (!frame || !rawTrack.length) return;

    const project = makeProjector(replayData.sessionInfo?.rotation);
    const track = rawTrack.map(([x, y]) => project(x, y));

    // Compute bounds
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const [x, y] of track) {
      if (x < minX) minX = x; if (x > maxX) maxX = x;
      if (y < minY) minY = y; if (y > maxY) maxY = y;
    }
    const pad = 40;
    const trackW = maxX - minX || 1;
    const trackH = maxY - minY || 1;
    const scaleX = (rect.width - pad * 2) / trackW;
    const scaleY = (rect.height - pad * 2) / trackH;
    const scale = Math.min(scaleX, scaleY);
    const offX = (rect.width - trackW * scale) / 2 - minX * scale;
    const offY = (rect.height - trackH * scale) / 2 - minY * scale;
    const toCanvas = (x, y) => {
      const [px, py] = project(x, y);
      return [px * scale + offX, py * scale + offY];
    };

    // Draw track outline
    ctx.beginPath();
    ctx.moveTo(track[0][0] * scale + offX, track[0][1] * scale + offY);
    for (let i = 1; i < track.length; i++) ctx.lineTo(track[i][0] * scale + offX, track[i][1] * scale + offY);
    ctx.strokeStyle = 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 10;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.stroke();

    // Draw DRS zones
    if (replayData.drsZones) {
      ctx.lineWidth = 10;
      ctx.strokeStyle = 'rgba(0,210,255,0.15)';
      for (const zone of replayData.drsZones) {
        if (!zone.length) continue;
        ctx.beginPath();
        ctx.moveTo(...toCanvas(zone[0][0], zone[0][1]));
        for (let i = 1; i < zone.length; i++) ctx.lineTo(...toCanvas(zone[i][0], zone[i][1]));
        ctx.stroke();
      }
    }

    // Draw drivers
    const drivers = frame.drivers || {};
    const driverCodes = Object.keys(drivers);
    // Sort so selected driver is drawn last (on top)
    driverCodes.sort((a, b) => (a === selectedDriver ? 1 : b === selectedDriver ? -1 : 0));

    const labels = [];
    for (const code of driverCodes) {
      const d = drivers[code];
      if (d.retired) continue; // retired cars are listed as OUT, not drawn on track
      const info = replayData.drivers?.[code];
      const color = info?.teamColor || '#fff';
      const isSelected = code === selectedDriver;
      const r = isSelected ? 7 : 5;
      const [cx, cy] = toCanvas(d.x, d.y);

      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      if (isSelected) {
        ctx.strokeStyle = '#fff';
        ctx.lineWidth = 2;
        ctx.stroke();
        // Glow
        ctx.beginPath();
        ctx.arc(cx, cy, 12, 0, Math.PI * 2);
        ctx.strokeStyle = color;
        ctx.globalAlpha = 0.3;
        ctx.lineWidth = 3;
        ctx.stroke();
        ctx.globalAlpha = 1;
      }

      // Drivers can share the same timing line, especially at the start.
      if (!isSelected && labels.some(([x, y]) => Math.abs(cx - x) < 24 && Math.abs(cy - y) < 11)) continue;
      labels.push([cx, cy]);
      ctx.font = '600 9px Outfit, sans-serif';
      ctx.fillStyle = '#fff';
      ctx.textAlign = 'center';
      ctx.fillText(code, cx, cy - r - 4);
    }

    // Safety car
    if (frame.safety_car) {
      const sc = frame.safety_car;
      const [sx, sy] = toCanvas(sc.x, sc.y);
      ctx.globalAlpha = sc.alpha || 1;
      ctx.beginPath();
      ctx.arc(sx, sy, 8, 0, Math.PI * 2);
      ctx.fillStyle = '#ffc906';
      ctx.fill();
      ctx.font = 'bold 8px Outfit, sans-serif';
      ctx.fillStyle = '#000';
      ctx.textAlign = 'center';
      ctx.fillText('SC', sx, sy + 3);
      ctx.globalAlpha = 1;
    }
  }, [replayData, frame, selectedDriver]);

  useEffect(() => { drawFrame(); }, [drawFrame]);

  // The race picker is a modal dialog: Escape closes it.
  useEffect(() => {
    if (!modalOpen) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setModalOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [modalOpen]);

  // Resize handler
  useEffect(() => {
    const handler = () => drawFrame();
    window.addEventListener('resize', handler);
    return () => window.removeEventListener('resize', handler);
  }, [drawFrame]);

  // Playback loop
  useEffect(() => {
    if (!playing || !replayData) return;
    const totalFrames = replayData.frames?.length || 0;
    const interval = (replayData.dt || 0.5) * 1000 / speed;

    playRef.current = setInterval(() => {
      setFrameIdx((prev) => {
        return Math.min(prev + 1, totalFrames - 1);
      });
    }, interval);

    return () => clearInterval(playRef.current);
  }, [playing, speed, replayData]);

  useEffect(() => {
    if (!playing || !replayData || frameIdx < replayData.frames.length - 1) return;
    if (chunksLoaded.loaded < chunksLoaded.total && !loadError) return;
    const stop = requestAnimationFrame(() => setPlaying(false));
    return () => cancelAnimationFrame(stop);
  }, [frameIdx, playing, replayData, chunksLoaded, loadError]);

  const togglePlay = useCallback(() => {
    if (!playing && chunksLoaded.loaded === chunksLoaded.total) {
      setFrameIdx((index) => index === replayData.frames.length - 1 ? 0 : index);
    }
    setPlaying((value) => !value);
  }, [playing, chunksLoaded, replayData]);

  // Keyboard shortcuts
  useEffect(() => {
    const handler = (e) => {
      if (!replayData || e.target.closest('input, select, button, a, textarea')) return;
      const totalFrames = replayData?.frames?.length || 0;
      switch (e.key) {
        case ' ': e.preventDefault(); togglePlay(); break;
        case 'ArrowLeft': setFrameIdx((p) => clampFrame(p - framesFor(5, replayData?.dt), totalFrames)); break;
        case 'ArrowRight': setFrameIdx((p) => clampFrame(p + framesFor(5, replayData?.dt), totalFrames)); break;
        case 'PageUp': setFrameIdx((p) => frameForLap(replayData?.frames, (replayData?.frames?.[p]?.lap || 1) + 1)); break;
        case 'PageDown': setFrameIdx((p) => frameForLap(replayData?.frames, Math.max(1, (replayData?.frames?.[p]?.lap || 1) - 1))); break;
        case 'r': case 'R': setFrameIdx(0); setPlaying(false); break;
        case '1': case '2': case '3': case '4':
          setSpeed((replayData.timingOnly ? [1, 5, 10, 20] : [0.5, 1, 2, 4])[Number(e.key) - 1]);
          break;
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [replayData, togglePlay]);

  const totalFrames = replayData?.frames?.length || 0;
  const currentLap = frame?.lap || 1;
  const totalLaps = replayData?.totalLaps || 1;

  // Build leaderboard from frame
  // dist is cumulative race distance; retired cars are listed last as OUT.
  const classified = Boolean(frame && frameIdx === totalFrames - 1 && !loadError &&
    chunksLoaded.loaded === chunksLoaded.total && currentLap === totalLaps &&
    Object.values(replayData.drivers || {}).some((d) => d.position === 1));
  const leaderboard = frame ? runningOrder(frame.drivers, replayData.drivers, classified) : [];

  const lapFallback = loadError && events.some((ev) => ev.round === selectedRound && ev.hasLapReplay) && (
    <button className="mx-2 underline text-cyan-200" onClick={() => selectRace(selectedRound, false, true)}>
      Play with recorded lap times
    </button>
  );

  return (
    <div className="h-[calc(100vh-4rem)] flex flex-col overflow-hidden bg-[#0a0a12]">
      {!modalOpen && !replayData && !loading && (
        <button className="m-auto rounded bg-red-700 px-6 py-3 font-bold" onClick={() => setModalOpen(true)}>Choose a race</button>
      )}
      {replayData && account.data?.authenticated && <div className="flex gap-3 bg-slate-900 px-4 py-1 text-xs">
        <button disabled={saving || saved.loading || !!saved.error} onClick={() => toggleSaved(replayData.eventName,
          saved.data?.replays?.find((r) => r.year === year && r.eventName === replayData.eventName)?.id)}>
          {saved.data?.replays?.some((r) => r.year === year && r.eventName === replayData.eventName) ? 'Remove bookmark' : 'Bookmark race'}
        </button>
        {(saveError || saved.error) && <span role="alert">{saveError || saved.error.message}</span>}
      </div>}
      {replayData && loadError && (
        <div role="alert" className="bg-amber-950 px-4 py-2 text-sm">
          Partial replay. Later frames could not load.{' '}
          <button className="underline" onClick={() => selectRace(selectedRound, true)}>Retry race</button>
          {lapFallback}
        </div>
      )}
      {/* Top Bar */}
      {replayData && (
        <div className="h-12 border-b border-white/[0.06] flex items-center justify-between px-4 shrink-0" style={{ background: 'rgba(12,12,20,0.95)', backdropFilter: 'blur(12px)' }}>
          <button onClick={() => { active.current?.abort(); loadToken.current += 1; setReplayData(null); setModalOpen(true); setPlaying(false); setRequestTelemetry(false); }}
            className="text-sm text-[#9a9ab0] hover:text-white transition-colors bg-transparent border-none cursor-pointer flex items-center gap-2">
            ← Back
          </button>
          <div className="flex items-center gap-3">
            <span className="hidden md:inline-block px-2 py-0.5 bg-[#e10600] text-white text-[0.6rem] font-bold rounded uppercase tracking-wider">Race Replay</span>
            <span className="px-2 text-center text-xs font-bold md:text-sm">{year} · {replayData.eventName}</span>
          </div>
          <div className="flex items-center gap-4 text-xs text-[#9a9ab0]">
            <div><span className="uppercase tracking-wider">Lap</span> <span className="text-white font-bold ml-1">{currentLap}/{totalLaps}</span></div>
            <div className="hidden sm:block"><span className="uppercase tracking-wider">Speed</span> <span className="text-white font-bold ml-1">{speed}x</span></div>
            {chunksLoaded.loaded < chunksLoaded.total && (
              <div aria-live="polite">Loading {chunksLoaded.loaded}/{chunksLoaded.total}</div>
            )}
          </div>
        </div>
      )}

      {/* Session Modal */}
      <AnimatePresence>
        {modalOpen && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
            <motion.div initial={{ scale: 0.9 }} animate={{ scale: 1 }} exit={{ scale: 0.9 }}
              role="dialog" aria-modal="true" aria-labelledby="replay-picker-title"
              className="glass rounded-[14px] p-8 max-w-lg w-full max-h-[80vh] overflow-y-auto">
              <h2 id="replay-picker-title" className="text-2xl font-black mb-1">🏁 Select a Race</h2>
              <p className="text-sm text-[#9a9ab0] mb-3">Choose a Grand Prix to replay</p>
              <Link href="/" className="inline-block mb-4 text-sm text-white underline">Back to dashboard</Link>
              <div className="mb-4 text-xs text-slate-300">
                <Link href="/login" className="underline">{account.data?.authenticated ? 'Manage account' : 'Sign in to bookmark races'}</Link>
              </div>
              <div className="flex items-center gap-3 mb-5">
                <label htmlFor="replay-season" className="text-xs text-[#9a9ab0] uppercase font-semibold">Season:</label>
                <Select id="replay-season" value={year} onChange={(e) => { setYear(+e.target.value); setRequestTelemetry(false); setLoadError(null); }}>
                  {seasonOptions(2014).map((y) => <option key={y} value={y}>{y}</option>)}
                </Select>
              </div>
              {races.data?.archive && (
                <div className="mb-4 rounded-lg border border-white/10 bg-white/[0.03] p-3 text-xs leading-relaxed text-slate-300">
                  <p><strong className="text-white">{events.length} races</strong> · Lap timing replays estimate car locations from recorded laps.</p>
                  {year >= 2018 && <label className="mt-2 flex cursor-pointer items-center gap-2">
                    <input type="checkbox" checked={requestTelemetry} onChange={(e) => setRequestTelemetry(e.target.checked)} />
                    Request full telemetry instead (requires provider coverage)
                  </label>}
                </div>
              )}
              {account.data?.authenticated && <p className="mb-3 text-xs text-slate-300">
                Saved races · {saved.data?.replays?.filter((r) => r.year === year).map((r) => r.eventName).join(', ') || 'None this season'}
              </p>}
              {(saveError || saved.error) && <p role="alert">{saveError || saved.error.message}</p>}
              {loadError && (
                <>
                  <ErrorState error={loadError} onRetry={undefined} />
                  {lapFallback}
                </>
              )}
              {races.error && <ErrorState error={races.error} onRetry={races.retry} />}
              {races.loading && <LoadingState label={`Loading races for ${year}…`} />}
              {races.data && !events.length && (
                <p className="text-sm text-[#9a9ab0] mb-4">{year < 2018 ? 'This season needs the local lap timing archive.' : 'No completed races found for ' + year + ' yet.'}</p>
              )}
              <div className="space-y-2">
                {events.map((ev) => (
                  <motion.button key={ev.round} whileHover={{ x: 4 }} onClick={() => selectRace(ev.round, true, ev.hasLapReplay && !ev.hasTelemetry && !requestTelemetry)}
                    className="w-full text-left p-3.5 rounded-lg bg-[#12121e] border border-white/[0.06] hover:border-[#e10600] hover:bg-[rgba(225,6,0,0.05)] transition-all cursor-pointer flex items-center justify-between group">
                    <div>
                      <div className="font-bold text-sm">{ev.name}</div>
                      {ev.hasLapReplay && <div className="text-xs text-cyan-300">
                        R{ev.round} · {ev.totalLaps} {ev.totalLaps === 1 ? 'lap' : 'laps'} · {ev.hasTelemetry ? 'Full telemetry replay' : requestTelemetry ? 'Request telemetry' : 'Historical timing replay (estimated positions)'}
                      </div>}
                      <div className="text-xs text-[#8c8ca3]">{ev.country} · {ev.date?.split(' ')[0]}</div>
                    </div>
                    <span className="text-[#e10600] opacity-0 group-hover:opacity-100 transition-opacity text-lg">→</span>
                  </motion.button>
                ))}
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Loading */}
      {loading && (
        <div className="fixed inset-0 z-40 flex flex-col items-center justify-center bg-[rgba(10,10,18,0.92)] backdrop-blur-md gap-5">
          <div className="w-12 h-12 border-4 border-white/[0.08] border-t-[#e10600] rounded-full" style={{ animation: 'spin 0.7s linear infinite' }} />
          <p className="text-sm text-[#9a9ab0] uppercase tracking-wide font-semibold">{loadingText}</p>
          <button type="button" className="text-sm text-white underline" onClick={() => {
            active.current?.abort(); loadToken.current += 1; setLoading(false); setModalOpen(true);
          }}>Choose another race</button>
        </div>
      )}

      {/* Main Replay Area */}
      {replayData && !loading && (
        <div className="flex-1 flex flex-col md:flex-row overflow-auto">
          {/* Leaderboard — below the track on phones, left column from md up */}
          <aside aria-label="Running order" className="order-last md:order-none w-full md:w-56 max-h-56 md:max-h-none border-t md:border-t-0 md:border-r border-white/[0.06] overflow-y-auto shrink-0" style={{ background: 'rgba(12,12,20,0.8)' }}>
            <div className="p-3 border-b border-white/[0.06]">
              <h3 className="text-[0.65rem] font-bold uppercase tracking-[2px] text-[#9a9ab0]">{classified ? 'Final classification' : 'Running order (estimated)'}</h3>
            </div>
            <div>
              {leaderboard.map((d, i) => (
                <button type="button" key={d.code} onClick={() => setSelectedDriver(d.code === selectedDriver ? '' : d.code)}
                  aria-pressed={d.code === selectedDriver}
                  className={`w-full text-left flex items-center gap-2 px-3 py-2 cursor-pointer transition-all text-xs border-b border-white/[0.03] ${d.code === selectedDriver ? 'bg-white/[0.06]' : 'hover:bg-white/[0.03]'}`}>
                  <span className="w-5 text-center font-black text-[#9a9ab0]">{classified ? d.info.position : i + 1}</span>
                  <span className="w-2 h-2 rounded-full shrink-0" style={{ background: d.info?.teamColor || '#fff' }} />
                  <span className="font-bold flex-1">{d.code}</span>
                  {classified ? <span>{d.info?.isRetired ? 'OUT' : 'P' + d.info.position}</span> : d.retired ? (
                    <span className="text-[10px] font-bold text-[#ffb3b0] border border-[#e10600]/50 rounded px-1">OUT</span>
                  ) : d.inPit ? (
                    <span className="text-[10px] font-bold text-[#f3d9a0] border border-[#e0b04a]/50 rounded px-1">PIT</span>
                  ) : (
                    <span className="text-[#adb0c5] tabular-nums">{replayData.timingOnly
                      ? (d.lastSeconds == null ? '—' : `${d.lastSeconds.toFixed(3)} s`)
                      : `${d.speed} km/h`}</span>
                  )}
                </button>
              ))}
            </div>
          </aside>

          {/* Canvas + Controls */}
          <div className="flex-1 flex flex-col min-w-0">
            {/* Weather */}
            {frame?.weather && (
              <div className="h-8 flex items-center gap-4 px-4 text-[0.65rem] text-[#9a9ab0] border-b border-white/[0.04] shrink-0">
                <span>🌡️ {frame.weather.air_temp}°C</span>
                <span>🛣️ {frame.weather.track_temp}°C</span>
                <span>💧 {frame.weather.humidity}%</span>
                <span>💨 {frame.weather.wind_speed} km/h</span>
                {frame.weather.rainfall && <span className="text-[#00d2ff]">🌧️ Rain</span>}
              </div>
            )}

            {/* Safety Car Banner */}
            {frame?.safety_car && (
              <div className="h-8 flex items-center justify-center gap-2 text-sm font-bold text-black bg-[#ffc906] shrink-0">
                🟡 SAFETY CAR <span className="font-normal text-xs">(marker position approximate)</span>
              </div>
            )}

            {!replayData.timingOnly && <div className="px-3 py-1 text-xs text-cyan-200">Full telemetry replay</div>}
            {replayData.timingOnly && (
              <div className="flex flex-wrap justify-between gap-1 border-b border-white/10 bg-slate-900 px-3 py-1.5 text-xs text-cyan-200">
                <strong>Historical timing replay · estimated car positions</strong>
                {Object.values(frame.drivers).some((d) => d.longInterval) && <span>Long lap interval · may include a stoppage</span>}
                <span>Last completed lap (s) · {Math.floor(frame.t / 60)}m {Math.floor(frame.t % 60)}s elapsed</span>
              </div>
            )}
            {/* Track Canvas */}
            <div className="flex-1 relative min-h-[200px]">
              {replayData.timingOnly && !Object.keys(frame.drivers).length &&
                <p className="absolute inset-x-0 top-4 text-center text-sm text-amber-200">No timing samples in this interval</p>}
              <canvas ref={canvasRef} className="absolute inset-0 w-full h-full" role="img"
                aria-label={`Track map for ${replayData.eventName}, lap ${currentLap} of ${totalLaps}. Leader: ${leaderboard[0]?.code || 'unknown'}.`} />
            </div>

            {/* Progress Bar */}
            <div className="px-4 py-2 border-t border-white/[0.06] shrink-0">
              <input type="range" aria-label="Replay position" min={0} max={Math.max(0, totalFrames - 1)} value={frameIdx} onChange={(e) => setFrameIdx(+e.target.value)}
                className="w-full h-1.5 rounded-full appearance-none cursor-pointer"
                style={{ background: `linear-gradient(to right, #e10600 ${totalFrames > 1 ? (frameIdx / (totalFrames - 1)) * 100 : 0}%, rgba(255,255,255,0.1) 0%)` }} />
              <div className="flex justify-between text-[0.6rem] text-[#8c8ca3] mt-1">
                <span>Lap 1</span><span>Lap {totalLaps}</span>
              </div>
            </div>

            {replayData.dataNotes?.length > 0 && (
              <details className="px-4 py-1 text-[0.65rem] text-[#8c8ca3] border-t border-white/[0.04]">
                <summary className="cursor-pointer">About this replay data</summary>
                <ul className="list-disc pl-4 py-1 space-y-0.5">
                  {replayData.dataNotes.map((note) => <li key={note}>{note}</li>)}
                </ul>
              </details>
            )}

            {/* Controls */}
            <div className="min-h-12 flex flex-wrap items-center justify-center gap-1 sm:gap-3 px-1 sm:px-4 border-t border-white/[0.06] shrink-0" style={{ background: 'rgba(12,12,20,0.9)' }}>
              <button onClick={() => { setFrameIdx(0); setPlaying(false); }} className="w-9 h-9 rounded-md bg-[#12121e] border border-white/[0.08] flex items-center justify-center text-white hover:border-[#e10600] transition-colors" title="Restart" aria-label="Restart">⏮</button>
              <button onClick={() => setFrameIdx((p) => Math.max(0, p - 20))} className="w-9 h-9 rounded-md bg-[#12121e] border border-white/[0.08] flex items-center justify-center text-white hover:border-[#e10600] transition-colors" title="Rewind" aria-label="Rewind">⏪</button>
              <button onClick={togglePlay} className="w-11 h-11 rounded-full bg-[#e10600] flex items-center justify-center text-white text-lg shadow-[0_0_16px_rgba(225,6,0,0.4)]" title="Play/Pause" aria-label={playing ? 'Pause' : 'Play'}>
                {playing ? '⏸' : '▶'}
              </button>
              <button onClick={() => setFrameIdx((p) => Math.min(totalFrames - 1, p + 20))} className="w-9 h-9 rounded-md bg-[#12121e] border border-white/[0.08] flex items-center justify-center text-white hover:border-[#e10600] transition-colors" title="Forward" aria-label="Forward">⏩</button>
              <div className="flex gap-0.5 sm:gap-1 sm:ml-3">
                {(replayData.timingOnly ? [1, 5, 10, 20] : [0.5, 1, 2, 4]).map((s) => (
                  <button key={s} onClick={() => setSpeed(s)}
                    className={`px-1 sm:px-2 py-1 rounded text-[0.65rem] font-bold transition-all ${speed === s ? 'bg-[#e10600] text-white' : 'bg-[#12121e] text-[#9a9ab0] border border-white/[0.08] hover:border-[#e10600]'}`}>
                    {s}x
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Driver Insights Panel */}
          {selectedDriver && (
            <aside className="w-56 border-l border-white/[0.06] overflow-y-auto shrink-0 hidden lg:block p-4" style={{ background: 'rgba(12,12,20,0.8)' }}>
              <h3 className="text-[0.65rem] font-bold uppercase tracking-[2px] text-[#9a9ab0] mb-3">Driver Insights</h3>
              {(() => {
                const d = frame?.drivers?.[selectedDriver];
                const info = replayData.drivers?.[selectedDriver];
                if (!d) return <p className="text-xs text-[#8c8ca3]">No data</p>;
                return (
                  <div className="space-y-3">
                    <div className="flex items-center gap-2 mb-3">
                      <span className="w-3 h-3 rounded-full" style={{ background: info?.teamColor }} />
                      <span className="font-bold text-sm">{selectedDriver}</span>
                      <span className="text-xs text-[#8c8ca3]">{info?.team}</span>
                    </div>
                    {(replayData.timingOnly ? [
                      ['Lap', d.lap],
                      ['Grid', info.grid ? 'P' + info.grid : '—'],
                      ['Last lap', d.lastSeconds == null ? '—' : `${d.lastSeconds.toFixed(3)} s`],
                    ] : [['Speed', `${d.speed} km/h`], ['Gear', d.gear], ['Throttle', `${d.throttle}%`], ['Brake', d.brake >= 0.5 ? 'On' : 'Off'],
                      ['DRS', d.drs >= 10 ? 'OPEN' : 'Closed'], ['Tyre', d.compound], ['Tyre Life', d.tyreLife == null ? '—' : `${d.tyreLife} laps`]
                    ]).map(([label, val]) => (
                      <div key={label} className="flex justify-between text-xs">
                        <span className="text-[#8c8ca3] uppercase tracking-wide">{label}</span>
                        <span className="font-bold tabular-nums">{val}</span>
                      </div>
                    ))}
                  </div>
                );
              })()}
            </aside>
          )}
        </div>
      )}
    </div>
  );
}
