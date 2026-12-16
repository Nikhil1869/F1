'use client';

import { ErrorState } from '@/components/ui/AsyncState';

import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import { getCalendar } from '@/lib/api';
import { seasonOptions } from '@/lib/constants';
import GlassCard from '@/components/ui/GlassCard';
import MetricCard from '@/components/ui/MetricCard';
import PageHeader from '@/components/ui/PageHeader';
import { Button, Select } from '@/components/ui/Button';

/** "+03:00" → minutes east of UTC. */
function offsetMinutes(offset) {
  const m = /^([+-])(\d{2}):(\d{2})$/.exec(offset || '');
  if (!m) return null;
  const mins = Number(m[2]) * 60 + Number(m[3]);
  return m[1] === '-' ? -mins : mins;
}

/** Format a UTC ISO time in the visitor's zone, or at the circuit's offset. */
function formatRaceTime(iso, gmtOffset, mode) {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const opts = { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' };
  if (mode === 'circuit') {
    const mins = offsetMinutes(gmtOffset);
    if (mins === null) return null;
    // Shift into the circuit's wall-clock time, then print it as UTC.
    const shifted = new Date(date.getTime() + mins * 60000);
    return `${shifted.toLocaleString(undefined, { ...opts, timeZone: 'UTC' })} (circuit time, UTC${gmtOffset})`;
  }
  return date.toLocaleString(undefined, { ...opts, timeZoneName: 'short' });
}

function CountdownUnit({ val, lbl }) {
  return (
    <div className="flex flex-col items-center">
      <span className="text-3xl md:text-5xl font-black text-white tabular-nums tracking-tighter" style={{ fontFamily: 'var(--font-titillium)' }}>
        {String(val).padStart(2, '0')}
      </span>
      <span className="text-[10px] text-[#9a9ab0] font-bold tracking-[2px]">{lbl}</span>
    </div>
  );
}

function CountdownDisplay({ remaining }) {
  if (remaining === null) return null;
  if (remaining <= 0) {
    return (
      <div className="text-2xl font-black text-white/70 tracking-widest mt-3">
        RACE START TIME REACHED
        <div className="text-xs font-semibold text-[#9a9ab0] tracking-normal mt-1">
          Based on the published schedule — this site has no live timing.
        </div>
      </div>
    );
  }
  const d = Math.floor(remaining / 86400);
  const h = Math.floor((remaining % 86400) / 3600);
  const m = Math.floor((remaining % 3600) / 60);
  const s = Math.floor(remaining % 60);
  return (
    <div className="flex items-start gap-4 mt-4" role="timer" aria-label={`${d} days ${h} hours ${m} minutes until race start`}>
      <CountdownUnit val={d} lbl="DAYS" /><span aria-hidden="true" className="text-3xl font-black text-white/20 mt-1">:</span>
      <CountdownUnit val={h} lbl="HRS" /><span aria-hidden="true" className="text-3xl font-black text-white/20 mt-1">:</span>
      <CountdownUnit val={m} lbl="MIN" /><span aria-hidden="true" className="text-3xl font-black text-white/20 mt-1">:</span>
      <CountdownUnit val={s} lbl="SEC" />
    </div>
  );
}

const STATUS_LABEL = { completed: 'Completed', next: 'Next race', upcoming: 'Upcoming' };

export default function CalendarPage() {
  const [year, setYear] = useState(String(new Date().getUTCFullYear()));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [timeMode, setTimeMode] = useState('local');
  const [now, setNow] = useState(() => Date.now());

  const load = async (y = year) => {
    setLoading(true);
    setError(null);
    try {
      setData(await getCalendar(y));
    } catch (e) {
      setData(null);
      setError(e);
    } finally {
      setLoading(false);
    }
  };

  // Load the current season on first visit.
  useEffect(() => {
    let active = true;
    getCalendar(new Date().getUTCFullYear())
      .then((res) => active && setData(res))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, []);

  // Tick once a second; the countdown is derived from the UTC start time,
  // so it stays correct however long the page is open.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  const next = data?.nextRace;
  const nextStart = next?.raceStartUtc ? Date.parse(next.raceStartUtc) : null;
  const remaining = nextStart ? Math.max(0, Math.floor((nextStart - now) / 1000)) : null;

  return (
    <div className="max-w-6xl mx-auto px-5 pb-16">
      <PageHeader title="Race —" gradient="Calendar" subtitle="Season schedule, podiums and countdown — times shown in your time zone" />

      <GlassCard className="mb-6">
        <div className="flex items-center gap-4 flex-wrap">
          <label className="text-xs text-[#9a9ab0] uppercase tracking-wide font-semibold flex items-center gap-2">
            Season:
            <Select value={year} onChange={(e) => setYear(e.target.value)}>
              {seasonOptions().map((y) => <option key={y} value={y}>{y}</option>)}
            </Select>
          </label>
          <Button onClick={() => load()} disabled={loading}>
            {loading ? 'Loading…' : 'Load calendar'}
          </Button>
          <fieldset className="flex items-center gap-3 text-xs text-[#9a9ab0] ml-auto">
            <legend className="sr-only">Time zone</legend>
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input type="radio" name="tz" value="local" checked={timeMode === 'local'} onChange={() => setTimeMode('local')} />
              My time zone
            </label>
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input type="radio" name="tz" value="circuit" checked={timeMode === 'circuit'} onChange={() => setTimeMode('circuit')} />
              Circuit time
            </label>
          </fieldset>
        </div>
      </GlassCard>

      {error && (
        <ErrorState error={error} onRetry={() => load()} />
      )}

      {data && !loading && (
        <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
          {next && (
            <GlassCard className="mb-6 relative overflow-hidden flex flex-col items-center py-10 text-center">
              <div className="absolute inset-0 pointer-events-none" style={{ background: 'radial-gradient(ellipse at center, rgba(225,6,0,0.15) 0%, transparent 70%)' }} />
              <div className="text-[10px] text-[#e10600] font-bold tracking-[4px] uppercase mb-1">NEXT RACE</div>
              <h2 className="text-3xl font-black text-white tracking-tight">
                <span aria-hidden="true">{next.flag}</span> {next.name}
              </h2>
              <div className="text-sm text-[#9a9ab0] tracking-wide mt-1">
                {formatRaceTime(next.raceStartUtc, next.gmtOffset, timeMode) || next.date} · {next.country}
              </div>
              <CountdownDisplay remaining={remaining} />
            </GlassCard>
          )}

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-3">
            <MetricCard label="Completed" value={data.completedRaces} />
            <MetricCard label="Remaining" value={data.totalRaces - data.completedRaces} />
            <MetricCard label="Total Races" value={data.totalRaces} />
          </div>
          <p className="text-xs text-[#8c8ca3] mb-6">
            {data.timeNote} Sources: {(data.sources || []).join(', ')}.
            {data.resultsPending > 0 && ` Results for ${data.resultsPending} race(s) are still loading — reload in a moment.`}
          </p>

          <ul className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {data.races.map((race) => (
              <li key={race.round}>
                <GlassCard className={`h-full flex flex-col relative overflow-hidden ${race.status === 'completed' ? 'opacity-90' : race.status === 'next' ? 'border-[#e10600]/50' : ''}`}>
                  <div className="flex items-center justify-between mb-3 border-b border-white/[0.06] pb-3">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-black text-[#e10600] tracking-widest">R{race.round}</span>
                      <span className="text-xl" aria-hidden="true">{race.flag}</span>
                    </div>
                    <div className="text-[10px] text-[#9a9ab0] uppercase tracking-widest font-semibold">{STATUS_LABEL[race.status]}</div>
                  </div>
                  <h3 className="text-lg font-bold text-white tracking-tight mb-1">{race.name.replace(' Grand Prix', ' GP')}</h3>
                  <div className="text-xs text-[#9a9ab0] mb-4">
                    {formatRaceTime(race.raceStartUtc, race.gmtOffset, timeMode) || race.date}
                  </div>

                  {race.status === 'completed' && race.podium?.length > 0 && (
                    <ol className="space-y-1 mt-auto" aria-label="Podium">
                      {race.podium.map((p, idx) => (
                        <li key={p.driver} className="flex items-center gap-2 text-xs">
                          <span className={`w-6 h-5 flex items-center justify-center rounded text-[10px] font-bold text-black ${idx === 0 ? 'bg-[#e0b04a]' : idx === 1 ? 'bg-[#b0b0b0]' : 'bg-[#cd7f32]'}`}>
                            P{idx + 1}
                          </span>
                          <span className="font-semibold text-white/80">{p.driver}</span>
                          <span className="text-[#8c8ca3]">{p.team}</span>
                        </li>
                      ))}
                    </ol>
                  )}
                  {race.status === 'completed' && race.resultsPending && (
                    <div className="mt-auto text-xs text-[#9a9ab0]">Results not available yet.</div>
                  )}
                </GlassCard>
              </li>
            ))}
          </ul>
        </motion.div>
      )}
    </div>
  );
}
