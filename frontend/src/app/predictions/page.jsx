'use client';

import { useMemo, useState } from 'react';
import Link from 'next/link';
import { getEvents, predict } from '@/lib/api';
import { useApi } from '@/hooks/useApi';
import { seasonOptions } from '@/lib/constants';
import GlassCard from '@/components/ui/GlassCard';
import PageHeader from '@/components/ui/PageHeader';
import { Select } from '@/components/ui/Button';
import { ErrorState, LoadingState } from '@/components/ui/AsyncState';
import DataStatusBadge from '@/components/ui/DataStatusBadge';

const pct = (v) => (v == null ? '—' : `${(v * 100).toFixed(1)}%`);
const num = (v, d = 3) => (v == null ? '—' : Number(v).toFixed(d));

function defaultRound(events) {
  const latestGrid = events.findLast((event) => event.completed ||
    event.sessions?.some((session) => session.id === 'Q' && session.status === 'completed'));
  return (latestGrid || events[0])?.round ?? null;
}

export default function PredictionsPage() {
  const [year, setYear] = useState(new Date().getUTCFullYear());
  const [round, setRound] = useState(null);

  const eventsReq = useApi(`events|${year}`, () => getEvents(year));
  const events = useMemo(() => eventsReq.data?.events || [], [eventsReq.data]);
  const roundValue = events.some((e) => e.round === round) ? round : defaultRound(events);
  const predReq = useApi(roundValue ? `predict|${year}|${roundValue}` : null, () => predict(year, roundValue));
  const data = predReq.data;

  return (
    <div className="max-w-6xl mx-auto px-5 pb-16">
      <PageHeader title="Race —" gradient="Predictions" subtitle="Podium chances from a model trained offline and tested on a later season — estimates, not results" />

      <GlassCard className="mb-5">
        <div className="flex flex-wrap items-end gap-4">
          <label className="flex flex-col gap-1 text-xs text-[#9a9ab0] uppercase tracking-wide font-semibold">
            Season
            <Select value={year} onChange={(e) => { setYear(Number(e.target.value)); setRound(null); }}>
              {seasonOptions().map((y) => <option key={y} value={y}>{y}</option>)}
            </Select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-[#9a9ab0] uppercase tracking-wide font-semibold">
            Grand Prix
            <Select value={roundValue ?? ''} onChange={(e) => setRound(Number(e.target.value))} disabled={!events.length}>
              {events.map((e) => <option key={e.round} value={e.round}>R{e.round} {e.name}{e.completed ? ' (completed)' : ''}</option>)}
            </Select>
          </label>
          <Link href="/advanced" className="text-xs font-semibold text-white underline ml-auto">How the model was evaluated →</Link>
        </div>
      </GlassCard>

      {eventsReq.loading && <LoadingState label={`Loading races for ${year}…`} />}
      {eventsReq.data && !events.length && <p role="status">No races are listed for {year} yet.</p>}
      {eventsReq.error && <ErrorState error={eventsReq.error} onRetry={eventsReq.retry} />}
      {predReq.error && <ErrorState error={predReq.error} onRetry={predReq.retry} />}
      {predReq.loading && <LoadingState label="Scoring the grid with the trained model…" />}

      {data && !predReq.loading && (
        <section aria-labelledby="pred-title">
          <div className="flex flex-wrap items-center gap-3 mb-3">
            <h2 id="pred-title" className="text-lg font-bold text-white">{data.event} {data.year}</h2>
            <DataStatusBadge provenance={data.provenance} />
            <span className="text-xs text-[#9a9ab0]">Model {data.modelVersion} · predicted {new Date(data.predictedAt).toLocaleString()} · grid from {data.gridSource}</span>
          </div>
          {data.inTrainingData && (
            <p role="note" className="mb-3 rounded-lg border border-[#e0b04a]/50 bg-[#e0b04a]/10 px-4 py-2 text-sm text-[#f3d9a0]">
              This race was in the model&apos;s training data, so comparing with the actual result is not a fair test.
            </p>
          )}

          <GlassCard accent className="mb-4 overflow-x-auto">
            <table className="w-full text-sm">
              <caption className="text-left text-xs text-[#9a9ab0] mb-2">
                Drivers ordered by predicted podium chance{data.raceStatus === 'completed' ? ', with the actual finishing position' : ''}.
              </caption>
              <thead className="text-[11px] uppercase tracking-wide text-[#9a9ab0]">
                <tr><th className="text-left py-1">#</th><th className="text-left">Driver</th><th className="text-left">Team</th><th className="text-right">Grid</th><th className="text-right">Podium chance</th>{data.raceStatus === 'completed' && <th className="text-right">Actual</th>}</tr>
              </thead>
              <tbody>
                {data.predictions.map((p) => (
                  <tr key={p.driver} className="border-t border-white/[0.06]">
                    <td className="py-1.5 text-[#9a9ab0]">{p.rank}</td>
                    <td className="font-bold">{p.driver}</td>
                    <td className="text-[#c8c8d6]">{p.team}</td>
                    <td className="text-right tabular-nums">{p.features.pit_lane_start ? 'Pit lane' : p.features.grid}</td>
                    <td className="text-right tabular-nums">{pct(p.probability)}</td>
                    {data.raceStatus === 'completed' && <td className="text-right tabular-nums">{p.actualPosition ? `P${p.actualPosition}` : 'DNF/—'}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </GlassCard>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <GlassCard>
              <h3 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-2">How good is the model?</h3>
              <p role="note" className="text-sm text-[#f3d9a0] mb-2">{data.evaluation.verdict}</p>
              <p className="text-xs text-[#8c8ca3] mb-2">Measured on {data.evaluation.testSeasons.join(', ')}, seasons it never saw during training. Lower log loss and Brier are better.</p>
              <table className="w-full text-sm">
                <thead className="text-[11px] uppercase text-[#9a9ab0]"><tr><th className="text-left">Metric</th><th className="text-right">Model</th><th className="text-right">Grid-only baseline</th></tr></thead>
                <tbody>
                  <tr><td>Log loss</td><td className="text-right">{num(data.evaluation.test.logLoss)}</td><td className="text-right">{num(data.evaluation.gridBaseline.logLoss)}</td></tr>
                  <tr><td>Brier score</td><td className="text-right">{num(data.evaluation.test.brier)}</td><td className="text-right">{num(data.evaluation.gridBaseline.brier)}</td></tr>
                  <tr><td>Podium finishers found (top-3 picks)</td><td className="text-right">{pct(data.evaluation.test.top3HitRate)}</td><td className="text-right">{pct(data.evaluation.gridBaseline.top3HitRate)}</td></tr>
                  <tr><td>Calibration error (ECE)</td><td className="text-right">{num(data.evaluation.test.expectedCalibrationError)}</td><td className="text-right">—</td></tr>
                </tbody>
              </table>
            </GlassCard>
            <GlassCard>
              <h3 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-2">Assumptions & limits</h3>
              <ul className="list-disc pl-5 text-sm text-[#c8c8d6] space-y-1">
                {[...data.assumptions, ...data.limitations].map((t) => <li key={t}>{t}</li>)}
              </ul>
              <p className="mt-3 text-xs text-[#8c8ca3]">{data.disclaimer}</p>
            </GlassCard>
          </div>
        </section>
      )}
    </div>
  );
}
