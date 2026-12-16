'use client';

import { getModelCard } from '@/lib/api';
import { useApi } from '@/hooks/useApi';
import GlassCard from '@/components/ui/GlassCard';
import PageHeader from '@/components/ui/PageHeader';
import { ErrorState, LoadingState } from '@/components/ui/AsyncState';

const num = (v, d = 4) => (v == null ? '—' : Number(v).toFixed(d));
const LABELS = {
  grid_baseline: 'Grid-only baseline', logistic_regression: 'Logistic regression',
  gradient_boosting: 'Gradient boosting', constant_rate: 'Constant podium rate',
};

export default function ModelCardPage() {
  const { data, error, loading, retry } = useApi('model-card', getModelCard);
  const chosen = data?.chosenModel;
  const test = chosen ? data.metrics[chosen].test : null;

  return (
    <div className="max-w-6xl mx-auto px-5 pb-16">
      <PageHeader title="Model —" gradient="Card" subtitle="How the podium model was trained and tested, in plain numbers" />
      {loading && <LoadingState label="Loading model card…" />}
      {error && <ErrorState error={error} onRetry={retry} />}
      {data && (
        <>
          <GlassCard className="mb-4">
            <p className="text-sm text-[#c8c8d6]">{data.task}</p>
            <p className="mt-2 text-xs text-[#9a9ab0]">
              Version {data.modelVersion} · trained {new Date(data.trainedAt).toLocaleString()} · chosen: {LABELS[chosen] || chosen} ({data.selection})
            </p>
            <p className="mt-1 text-xs text-[#9a9ab0]">
              Train seasons {data.data.trainSeasons.join(', ')} · validation {data.data.validationSeason} · test {data.data.testSeasons.join(', ')} ·
              {' '}{data.data.rows.train + data.data.rows.validation + data.data.rows.test} driver-race rows · data hash {String(data.data.sha256 || '').slice(0, 12)}
            </p>
          </GlassCard>

          {data.summary?.verdict && (
            <GlassCard className="mb-4">
              <h2 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-2">Is it better than the starting grid?</h2>
              <p role="note" className="text-sm text-[#f3d9a0]">{data.summary.verdict}</p>
              {data.comparisonToGridBaseline && (
                <p className="mt-2 text-xs text-[#9a9ab0]">
                  Model minus grid baseline over {data.comparisonToGridBaseline.races} test races (95% bootstrap interval, resampling races):
                  {' '}log loss {data.comparisonToGridBaseline.logLoss.modelMinusBaseline} [{data.comparisonToGridBaseline.logLoss.ci95.join(', ')}],
                  {' '}Brier {data.comparisonToGridBaseline.brier.modelMinusBaseline} [{data.comparisonToGridBaseline.brier.ci95.join(', ')}].
                  {' '}Negative favours the model; an interval containing 0 means no measurable difference.
                </p>
              )}
            </GlassCard>
          )}

          <GlassCard accent className="mb-4 overflow-x-auto">
            <h2 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-2">Test-season results (never used for training or tuning)</h2>
            <table className="w-full text-sm">
              <thead className="text-[11px] uppercase text-[#9a9ab0]">
                <tr><th className="text-left">Model</th><th className="text-right">Log loss</th><th className="text-right">Brier</th><th className="text-right">Top-3 hit rate</th><th className="text-right">Macro F1</th><th className="text-right">Accuracy</th><th className="text-right">ECE</th></tr>
              </thead>
              <tbody>
                {Object.entries(data.metrics).map(([name, m]) => (
                  <tr key={name} className={`border-t border-white/[0.06] ${name === chosen ? 'font-bold text-white' : 'text-[#c8c8d6]'}`}>
                    <td className="py-1.5">{LABELS[name] || name}{name === chosen ? ' (chosen)' : ''}</td>
                    <td className="text-right">{num(m.test.logLoss)}</td><td className="text-right">{num(m.test.brier)}</td>
                    <td className="text-right">{num(m.test.top3HitRate, 3)}</td><td className="text-right">{num(m.test.macroF1, 3)}</td>
                    <td className="text-right">{num(m.test.accuracy, 3)}</td><td className="text-right">{num(m.test.expectedCalibrationError)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-xs text-[#8c8ca3]">Only about 15% of driver-race rows are podiums, so accuracy alone is misleading: predicting &quot;no podium&quot; for everyone already scores about 85%.</p>
          </GlassCard>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <GlassCard>
              <h2 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-2">Calibration (test season)</h2>
              <table className="w-full text-sm">
                <thead className="text-[11px] uppercase text-[#9a9ab0]"><tr><th className="text-left">Predicted</th><th className="text-right">Rows</th><th className="text-right">Mean predicted</th><th className="text-right">Observed</th></tr></thead>
                <tbody>{test.calibration.map((c) => (
                  <tr key={c.bin} className="border-t border-white/[0.06]"><td>{c.bin}</td><td className="text-right">{c.count}</td><td className="text-right">{num(c.meanPredicted, 3)}</td><td className="text-right">{num(c.observedRate, 3)}</td></tr>
                ))}</tbody>
              </table>
            </GlassCard>
            <GlassCard>
              <h2 className="text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-2">Features (all known before the race)</h2>
              <dl className="text-sm space-y-1">{data.features.map((f) => (
                <div key={f.name}><dt className="font-mono text-xs text-white">{f.name}</dt><dd className="text-[#c8c8d6]">{f.description}</dd></div>
              ))}</dl>
              <h2 className="mt-4 text-xs font-bold text-[#9a9ab0] uppercase tracking-[1.5px] mb-1">Limitations</h2>
              <ul className="list-disc pl-5 text-sm text-[#c8c8d6]">{data.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
            </GlassCard>
          </div>
        </>
      )}
    </div>
  );
}
