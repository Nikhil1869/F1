'use client';

import { Suspense, useMemo, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import {
  CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import { getEvents, getSessionDrivers, getSessionLaps, getTelemetry } from '@/lib/api';
import { CYAN, F1_RED, seasonOptions } from '@/lib/constants';
import { useApi } from '@/hooks/useApi';
import {
  isComplete, parseLap, parseSelection, reconcileDrivers, reconcileRound, reconcileSession,
  selectionToQuery, sessionOptions,
} from '@/lib/selection';
import { buildRows, CHANNELS, describeComparison, hasChannel } from '@/lib/telemetryChart';
import GlassCard from '@/components/ui/GlassCard';
import PageHeader from '@/components/ui/PageHeader';
import { Button, Select } from '@/components/ui/Button';
import { ChartSkeleton } from '@/components/ui/Skeleton';
import { ErrorState, LoadingState } from '@/components/ui/AsyncState';
import DataStatusBadge from '@/components/ui/DataStatusBadge';

function Field({ label, children, hint }) {
  return (
    <label className="flex flex-col gap-1 text-xs text-[#9a9ab0] uppercase tracking-wide font-semibold">
      {label}
      {children}
      {hint && <span className="normal-case tracking-normal font-normal text-[11px] text-[#8c8ca3]">{hint}</span>}
    </label>
  );
}

function ChartTooltip({ active, payload, label, unit }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="glass rounded-lg px-3 py-2 text-xs">
      <div className="text-[#9a9ab0] mb-1">{label} m</div>
      {payload.map((p) => (
        <div key={p.dataKey} style={{ color: p.color }} className="font-semibold">
          {p.name}: {p.value == null ? 'no data' : `${Number(p.value).toFixed(p.dataKey.endsWith('delta') ? 3 : 1)}${unit ? ` ${unit}` : ''}`}
        </div>
      ))}
    </div>
  );
}

function ChannelChart({ rows, channel, refName, cmpName, height = 220 }) {
  return (
    <GlassCard accent>
      <h3 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-3">
        {channel.label}{channel.unit ? ` (${channel.unit})` : ''}
      </h3>
      <ResponsiveContainer width="100%" height={height}>
        <LineChart syncId="distance" data={rows} margin={{ left: -10, right: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
          <XAxis dataKey="dist" type="number" domain={['dataMin', 'dataMax']} tick={{ fill: '#9a9ab0', fontSize: 11 }}
            tickFormatter={(v) => `${Math.round(v / 100) / 10}k`} label={{ value: 'Distance (m)', position: 'insideBottomRight', offset: -4, fill: '#8c8ca3', fontSize: 10 }} />
          <YAxis tick={{ fill: '#9a9ab0', fontSize: 11 }} allowDecimals={!channel.step} />
          <Tooltip content={<ChartTooltip unit={channel.unit} />} />
          <Line type={channel.step ? 'stepAfter' : 'linear'} dataKey={`a_${channel.key}`} name={refName}
            stroke={F1_RED} strokeWidth={1.5} dot={false} connectNulls={false} isAnimationActive={false} />
          <Line type={channel.step ? 'stepAfter' : 'linear'} dataKey={`b_${channel.key}`} name={cmpName}
            stroke={CYAN} strokeWidth={1.5} dot={false} connectNulls={false} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </GlassCard>
  );
}

function LapSelect({ id, value, onChange, laps }) {
  return (
    <Select id={id} value={String(value)} onChange={(e) => onChange(parseLap(e.target.value))}>
      <option value="fastest">Fastest lap</option>
      {(laps || []).map((l) => (
        <option key={l.lap} value={l.lap}>
          Lap {l.lap}{l.lapTime ? ` · ${l.lapTime.toFixed(3)}s` : ' · no time'}{l.pitIn || l.pitOut ? ' · pit' : ''}{l.deleted ? ' · deleted' : ''}
        </option>
      ))}
    </Select>
  );
}

function TelemetryLab() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const fromUrl = useMemo(() => parseSelection(params), [params]);

  const [year, setYear] = useState(fromUrl.year || new Date().getUTCFullYear() - 1);
  const [round, setRound] = useState(fromUrl.round);
  const [session, setSession] = useState(fromUrl.session);
  const [picked, setPicked] = useState([fromUrl.d1, fromUrl.d2]);
  const [laps, setLaps] = useState([fromUrl.lap1, fromUrl.lap2]);
  const [requested, setRequested] = useState(isComplete(fromUrl) ? fromUrl : null);
  const [warmSession, setWarmSession] = useState(null);
  const resetComparison = (resetLaps = false) => {
    if (requested) setWarmSession(`drivers|${requested.year}|${requested.round}|${requested.session}`);
    setRequested(null);
    if (resetLaps) setLaps(['fastest', 'fastest']);
    router.replace(pathname, { scroll: false });
  };
  const [showAll, setShowAll] = useState(false);

  // Level 1: Grand Prix list for the season
  const eventsReq = useApi(`events|${year}`, (signal) => getEvents(year, signal));
  const events = useMemo(() => eventsReq.data?.events || [], [eventsReq.data]);
  const roundValue = events.length ? reconcileRound(events, round) : null;
  const event = events.find((e) => e.round === roundValue);

  // Level 2: sessions of that Grand Prix
  const sessionValue = event ? reconcileSession(event, session) : null;

  // Level 3: drivers who took part in that session
  const driversKey = roundValue && sessionValue ? `drivers|${year}|${roundValue}|${sessionValue}` : null;
  const driversReq = useApi(driversKey, (signal) => getSessionDrivers(year, roundValue, sessionValue, signal));
  const drivers = useMemo(() => driversReq.data?.drivers || [], [driversReq.data]);
  const [d1, d2] = drivers.length ? reconcileDrivers(drivers, picked) : [null, null];

  const selection = { year, round: roundValue, session: sessionValue, d1, d2, lap1: laps[0], lap2: laps[1] };
  const ready = isComplete(selection);

  // Level 4: the comparison itself (explicit button — it can be slow on a cold cache)
  const telKey = requested ? `tel|${selectionToQuery(requested)}` : null;
  const telReq = useApi(telKey, (signal) => getTelemetry({ ...requested }, signal));
  const data = telReq.data;

  // Lap lists only once the session is warm (after a successful comparison)
  const warm = data || (driversKey && driversKey === warmSession);
  const lapsKey1 = warm && d1 ? `laps|${year}|${roundValue}|${sessionValue}|${d1}` : null;
  const lapsKey2 = warm && d2 ? `laps|${year}|${roundValue}|${sessionValue}|${d2}` : null;
  const laps1 = useApi(lapsKey1, (signal) => getSessionLaps(year, roundValue, sessionValue, d1, signal));
  const laps2 = useApi(lapsKey2, (signal) => getSessionLaps(year, roundValue, sessionValue, d2, signal));

  const rows = useMemo(() => buildRows(data), [data]);
  const visible = CHANNELS.filter((c) => hasChannel(rows, c.key) && (showAll || c.key === 'speed' || c.key === 'throttle'));

  const compare = () => {
    if (!ready) return;
    setRequested(selection);
    router.replace(`${pathname}?${selectionToQuery(selection)}`, { scroll: false });
  };

  return (
    <div className="max-w-6xl mx-auto px-5 pb-16">
      <PageHeader title="Telemetry —" gradient="Lab" subtitle="Compare two laps point by point around the circuit" />

      <GlassCard className="mb-5">
        <form className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-3 items-end" onSubmit={(e) => { e.preventDefault(); compare(); }}>
          <Field label="Season">
            <Select value={year} onChange={(e) => { resetComparison(true); setYear(Number(e.target.value)); setRound(null); }}>
              {seasonOptions().map((y) => <option key={y} value={y}>{y}</option>)}
            </Select>
          </Field>
          <Field label="Grand Prix">
            <Select value={roundValue ?? ''} disabled={!events.length} onChange={(e) => { resetComparison(true); setRound(Number(e.target.value)); }}>
              {!events.length && <option value="">{eventsReq.loading ? 'Loading…' : 'No races'}</option>}
              {events.map((e) => {
                const done = e.sessions.some((s) => s.status === 'completed');
                return <option key={e.round} value={e.round} disabled={!done}>R{e.round} {e.name.replace(' Grand Prix', '')}{done ? '' : ' (upcoming)'}</option>;
              })}
            </Select>
          </Field>
          <Field label="Session">
            <Select value={sessionValue ?? ''} disabled={!event} onChange={(e) => { resetComparison(true); setSession(e.target.value); }}>
              {sessionOptions(event).map((s) => (
                <option key={s.id} value={s.id} disabled={s.disabled}>{s.name}{s.reason ? ` (${s.reason.toLowerCase()})` : ''}</option>
              ))}
            </Select>
          </Field>
          <Field label="Driver A">
            <Select value={d1 ?? ''} disabled={!drivers.length} onChange={(e) => { resetComparison(); setPicked([e.target.value, d2]); setLaps(['fastest', laps[1]]); }}>
              {drivers.map((d) => <option key={d.driver} value={d.driver}>{d.driver} · {d.team}</option>)}
            </Select>
          </Field>
          <Field label="Lap A">
            <LapSelect id="lap-a" value={laps[0]} laps={laps1.data?.laps} onChange={(v) => { resetComparison(); setLaps([v, laps[1]]); }} />
          </Field>
          <Field label="Driver B">
            <Select value={d2 ?? ''} disabled={!drivers.length} onChange={(e) => { resetComparison(); setPicked([d1, e.target.value]); setLaps([laps[0], 'fastest']); }}>
              {drivers.map((d) => <option key={d.driver} value={d.driver}>{d.driver} · {d.team}</option>)}
            </Select>
          </Field>
          <Field label="Lap B">
            <LapSelect id="lap-b" value={laps[1]} laps={laps2.data?.laps} onChange={(v) => { resetComparison(); setLaps([laps[0], v]); }} />
          </Field>
          <div className="col-span-2 md:col-span-4 lg:col-span-7 flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={!ready || telReq.loading}>{telReq.loading ? 'Loading telemetry…' : 'Compare laps'}</Button>
            {!ready && drivers.length > 0 && d1 === d2 && laps[0] === laps[1] && (
              <span className="text-xs text-[#9a9ab0]">Pick two drivers, or two different laps of one driver.</span>
            )}
            <span className="text-xs text-[#8c8ca3]">Lap lists appear after the first comparison loads the session.</span>
          </div>
        </form>
      </GlassCard>

      {eventsReq.error && <ErrorState error={eventsReq.error} onRetry={eventsReq.retry} />}
      {driversReq.loading && <LoadingState label="Loading the session entry list…" />}
      {driversReq.error && <ErrorState error={driversReq.error} onRetry={driversReq.retry} />}
      {telReq.error && <ErrorState error={telReq.error} onRetry={telReq.retry} />}

      {telReq.loading && (
        <LoadingState label="Loading telemetry — the first load of a session can take a minute">
          <div className="grid grid-cols-1 gap-4"><ChartSkeleton /></div>
        </LoadingState>
      )}

      {data && !telReq.loading && (
        <section aria-labelledby="tel-results">
          <div className="flex flex-wrap items-center gap-3 mb-3">
            <h2 id="tel-results" className="text-sm font-bold text-white">{data.session}</h2>
            <DataStatusBadge provenance={data.provenance} />
          </div>
          <p className="sr-only">{describeComparison(data)}</p>

          <div className="grid grid-cols-2 gap-3 mb-4">
            {[data.reference, data.compare].map((name, i) => (
              <GlassCard key={name}>
                <div className="text-xs uppercase tracking-wide" style={{ color: i === 0 ? F1_RED : CYAN }}>{name}</div>
                <div className="text-xl font-black text-white tabular-nums">{data.laps[name]?.lapTimeFormatted || '—'}</div>
                <div className="text-xs text-[#9a9ab0]">Lap {data.laps[name]?.lap} · {data.laps[name]?.compound}</div>
              </GlassCard>
            ))}
          </div>

          <GlassCard accent className="mb-4">
            <h3 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-1">Gap along the lap (s)</h3>
            <p className="text-[11px] text-[#8c8ca3] mb-3">{data.deltaNote}</p>
            <ResponsiveContainer width="100%" height={180}>
              <LineChart syncId="distance" data={rows} margin={{ left: -10, right: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                <XAxis dataKey="dist" type="number" domain={['dataMin', 'dataMax']} tick={{ fill: '#9a9ab0', fontSize: 11 }} tickFormatter={(v) => `${Math.round(v / 100) / 10}k`} />
                <YAxis tick={{ fill: '#9a9ab0', fontSize: 11 }} />
                <ReferenceLine y={0} stroke="rgba(255,255,255,0.3)" />
                <Tooltip content={<ChartTooltip unit="s" />} />
                <Line dataKey="delta" name={`${data.compare} vs ${data.reference}`} stroke="#e0b04a" dot={false} connectNulls={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </GlassCard>

          <div className="flex items-center justify-between mb-3">
            <span className="text-xs text-[#9a9ab0]">Showing {visible.length} channel(s)</span>
            <button type="button" className="text-xs font-semibold text-white underline" aria-pressed={showAll} onClick={() => setShowAll((v) => !v)}>
              {showAll ? 'Show fewer channels' : 'Show all channels (brake, gear, RPM)'}
            </button>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {visible.map((c) => <ChannelChart key={c.key} rows={rows} channel={c} refName={data.reference} cmpName={data.compare} />)}
          </div>

          <details className="mt-5 text-sm text-[#c8c8d6]">
            <summary className="cursor-pointer font-semibold text-white">How to read these charts</summary>
            <div className="mt-2 space-y-2 text-[13px]">
              <p>{data.alignment.explanation}</p>
              <p>Where speed drops sharply and brake turns on, the driver is braking for a corner. The lowest speed is roughly the apex; the point where throttle returns to 100% shows how early they could accelerate out.</p>
              <p>The gap chart rises where {data.compare} loses time and falls where they gain it.</p>
              <ul className="list-disc pl-5">{data.alignment.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
            </div>
          </details>
        </section>
      )}
    </div>
  );
}

export default function TelemetryPage() {
  return (
    <Suspense fallback={<LoadingState label="Loading telemetry lab…" />}>
      <TelemetryLab />
    </Suspense>
  );
}
