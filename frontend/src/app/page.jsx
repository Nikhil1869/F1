'use client';

import { ErrorState } from '@/components/ui/AsyncState';

import { useState, useEffect } from 'react';
import { motion } from 'framer-motion';
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell,
} from 'recharts';
import { useApi } from '@/hooks/useApi';
import { getEvents, getTeamPoints } from '@/lib/api';
import Link from 'next/link';
import Image from 'next/image';
import { CHART_COLORS, TEAM_COLORS } from '@/lib/constants';
import GlassCard from '@/components/ui/GlassCard';
import MetricCard from '@/components/ui/MetricCard';
import { CardGridSkeleton, MetricSkeleton } from '@/components/ui/Skeleton';

const stagger = { hidden: {}, visible: { transition: { staggerChildren: 0.08 } } };
const fadeUp = { hidden: { opacity: 0, y: 20 }, visible: { opacity: 1, y: 0 } };

function CustomTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="glass rounded-lg px-3 py-2 text-xs">
      <p className="font-bold text-white mb-1">{label}</p>
      {payload.map((p, i) => (
        <p key={i} style={{ color: p.fill || p.color }}>{p.value} pts</p>
      ))}
    </div>
  );
}

export default function DashboardPage() {
  const [data, setData] = useState(null);
  const year = new Date().getUTCFullYear();
  const schedule = useApi(`schedule|${year}`, (signal) => getEvents(year, signal));
  const next = schedule.data?.events?.find((event) => event.sessions?.some((s) => s.id === 'R' && s.status === 'upcoming'));
  const [team, setTeam] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    getTeamPoints()
      .then(setData)
      .catch((e) => setError(e))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div className="max-w-6xl mx-auto px-5 pb-16">
        <HeroSection />
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-4">
          <MetricSkeleton /><MetricSkeleton /><MetricSkeleton />
        </div>
        <CardGridSkeleton />
      </div>
    );
  }

  const teamData = data?.teams?.map((t, i) => ({ name: t.TeamName, points: t.Points, fill: TEAM_COLORS[t.TeamName] || CHART_COLORS[i % CHART_COLORS.length] })) || [];
  const driverData = data?.drivers?.map((d, i) => ({ name: d.Abbreviation, points: d.Points, fill: TEAM_COLORS[d.TeamName] || CHART_COLORS[i % CHART_COLORS.length] })) || [];

  return (
    <div className="max-w-6xl mx-auto px-5 pb-16">
      <HeroSection />

      {error && (
        <ErrorState error={error} onRetry={() => window.location.reload()} />
      )}
      {data && (
        <p className="mb-4 text-xs text-[#8c8ca3]">
          Latest completed Grand Prix: {data.year} round {data.round}. Points: {data.pointsMethod}. Source: {data.dataSource}. {data.generatedAt && `Processed ${new Date(data.generatedAt).toLocaleString()}`}
        </p>
      )}

      {data && <>
      {/* Stats Row */}
      <motion.div variants={stagger} initial="hidden" animate="visible" className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
        <motion.div variants={fadeUp}><MetricCard label={`Grand Prix${data?.year ? ` · ${data.year}` : ''}`} value={data?.race || '—'} small /></motion.div>
        <motion.div variants={fadeUp}><MetricCard label="Teams" value={data?.teams?.length || 0} /></motion.div>
        <motion.div variants={fadeUp}><MetricCard label="Race winner" value={data.drivers?.find(d => d.Position === 1)?.Abbreviation || "—"} /></motion.div>
      </motion.div>

      <section aria-label="Season briefing" className="mb-6 grid gap-3 md:grid-cols-2">
        <Link href="/season" className="rounded-xl border border-white/10 bg-[#10131c] p-4 hover:border-cyan-300">
          <h2 className="text-xs font-bold uppercase tracking-widest text-cyan-300">{data.year} · Grand Prix points</h2>
          <div className="my-2 flex flex-wrap gap-5 font-bold tabular-nums">
            {Object.entries(data.gpLeaders?.points || {}).sort((a, b) => b[1] - a[1]).map(([name, points]) => <span key={name}>{name} {points}</span>)}
          </div>
          <span className="text-xs text-slate-300">{data.gpLeaders && `F1DB through R${data.gpLeaders.through} · Excludes sprints. `}Season standings →</span>
        </Link>
        <Link href="/calendar" className="rounded-xl border border-white/10 bg-[#10131c] p-4 hover:border-cyan-300">
          <h2 className="text-xs font-bold uppercase tracking-widest text-cyan-300">{year} · Next Grand Prix</h2>
          <div className="my-2 font-bold">{schedule.loading ? 'Checking schedule…' : schedule.error ? 'Schedule unavailable' : next?.name || 'No further races listed'}</div>
          <span className="text-xs text-slate-300">Race calendar →</span>
        </Link>
      </section>
      <details className="mb-5 rounded-xl border border-white/10 px-4 py-3 text-sm">
        <summary className="cursor-pointer font-semibold">Learn · How do drivers contribute to team points?</summary>
        <p className="my-3 text-slate-300">Choose a constructor to compare its race total with the contributions from top-ten finishers. Season totals can also include sprints.</p>
        <select aria-label="Explore team points" className="rounded bg-slate-800 p-2" value={team} onChange={(event) => setTeam(event.target.value)}>
          <option value="">Choose a constructor</option>
          {teamData.map((entry) => <option key={entry.name}>{entry.name}</option>)}
        </select>
        {team && <p aria-live="polite" className="mt-3 text-cyan-300">
          {data.drivers.filter((d) => d.TeamName === team).map((d) => `${d.Abbreviation} ${d.Points}`).join(' + ') || 'No top-ten finisher'} · {team} total {teamData.find((d) => d.name === team)?.points} pts
        </p>}
      </details>
      {/* Charts Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <GlassCard accent>
          <h2 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-4">Constructor points this race</h2>
          <div className="w-full min-w-[200px] min-h-[100px] h-[300px]">
            <ResponsiveContainer width="100%" height="100%" minWidth={0} minHeight={0}>
              <BarChart data={teamData} layout="vertical" margin={{ left: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
                <XAxis type="number" tick={{ fill: '#9a9ab0', fontSize: 11 }} />
                <YAxis type="category" dataKey="name" tick={{ fill: '#9a9ab0', fontSize: 11 }} width={100} />
                <Tooltip content={<CustomTooltip />} cursor={{ fill: 'rgba(255,255,255,0.03)' }} />
                <Bar dataKey="points" radius={[0, 6, 6, 0]} animationDuration={1200}>
                  {teamData.map((entry, i) => (
                    <Cell key={i} fill={entry.fill} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </GlassCard>

        <GlassCard accent>
          <h2 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-4">Top 10 finishers · points this race</h2>
          <div className="w-full min-w-[200px] min-h-[100px] h-[300px]">
            <ResponsiveContainer width="100%" height="100%" minWidth={0} minHeight={0}>
              <BarChart data={driverData} margin={{ bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
                <XAxis dataKey="name" tick={{ fill: '#9a9ab0', fontSize: 11 }} />
                <YAxis tick={{ fill: '#9a9ab0', fontSize: 11 }} />
                <Tooltip content={<CustomTooltip />} cursor={{ fill: 'rgba(255,255,255,0.03)' }} />
                <Bar dataKey="points" radius={[6, 6, 0, 0]} animationDuration={1200}>
                  {driverData.map((entry, i) => (
                    <Cell key={i} fill={entry.fill} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </GlassCard>
      </div>
      </>}
    </div>
  );
}

function HeroSection() {
  return (
    <header className="race-hero">
      <div className="race-hero-copy">
        <h1>F1 Data Lab</h1>
        <p>Explore race results, compare driver telemetry and replay a Grand Prix lap by lap.</p>
        <div className="race-hero-actions">
          <Link href="/telemetry">Compare telemetry <span aria-hidden="true">↗</span></Link>
          <Link href="/replay">Race replay <span aria-hidden="true">→</span></Link>
        </div>
      </div>
      <figure className="circuit-plate">
        <Image src="/shanghai-lap45.webp" width={960} height={456} sizes="(max-width: 680px) 90vw, 480px"
          alt="Shanghai circuit coloured by sampled speed on Fernando Alonso’s lap 45, from cyan at 82 km/h to red at 330 km/h" priority />
        <div className="flex items-center gap-2 px-2 pb-2 font-mono text-[11px] text-slate-300">
          <span>82</span><span aria-hidden="true" className="h-1 min-w-10 flex-1 rounded"
            style={{ background: 'linear-gradient(90deg, #5ecee7, #eeefdb, #ff9b5c, #ff5039)' }} />
          <span>330 km/h</span>
        </div>
        <figcaption><span>Shanghai · 2024</span><span>Alonso · Lap 45</span></figcaption>
      </figure>
    </header>
  );
}
