"use client";

/**
 * /strategy page
 *
 * Tyre strategy Gantt chart for a race session.
 * Follows the exact same pattern as your telemetry page:
 *   1. useSessionLoader pre-loads the session (progress bar)
 *   2. Once ready, fetch /api/strategy (instant, cached)
 *   3. Render StrategyGanttChart
 */

import PageHeader from "@/components/ui/PageHeader";
import { useState, useEffect } from "react";
import { useSessionLoader } from "@/hooks/useSessionLoader";
import StrategyGanttChart from "@/components/StrategyGanttChart";
import { getStrategy } from "@/lib/api";



function GlassCard({ children, style = {} }) {
  return (
    <div
      style={{
        background: "var(--color-background-primary)",
        border: "0.5px solid var(--color-border-tertiary)",
        borderRadius: "var(--border-radius-lg)",
        padding: "1rem 1.25rem",
        ...style,
      }}
    >
      {children}
    </div>
  );
}

function ProgressBar({ message = "" }) {
  // Indeterminate: FastF1 downloads do not report real progress.
  return (
    <GlassCard style={{ marginBottom: "1rem" }}>
      <div role="status" aria-live="polite" style={{ fontSize: "12px", fontWeight: 500, marginBottom: "8px" }}>
        {message || "Loading session..."}
      </div>
      <div
        style={{
          width: "100%",
          height: "4px",
          borderRadius: "2px",
          background: "var(--color-background-secondary)",
          overflow: "hidden",
        }}
      >
        <div className="indeterminate-bar" />
      </div>
    </GlassCard>
  );
}

export default function StrategyPage() {
  const [year, setYear] = useState(2024);
  const [round, setRound] = useState(5);
  const sessionType = "R"; // strategy only makes sense for race sessions

  // Inputs are validated before any request is made.
  const maxYear = new Date().getUTCFullYear();
  const validYear = Number.isInteger(year) && year >= 2018 && year <= maxYear;
  const validRound = Number.isInteger(round) && round >= 1 && round <= 30;
  const requestKey = validYear && validRound ? `${year}-${round}` : null;

  // Laps are enough for stints — no need for the heavy telemetry load.
  const {
    loading: sessionLoading,
    error: sessionError,
    ready: sessionReady,
  } = useSessionLoader(validYear ? year : null, validRound ? round : null, sessionType, false);

  const [result, setResult] = useState({ key: null, data: null, error: null });
  const [selected, setSelected] = useState(null);

  useEffect(() => {
    if (!sessionReady || !requestKey) return undefined;
    let cancelled = false;
    getStrategy(year, round, sessionType)
      .then((json) => !cancelled && setResult({ key: requestKey, data: json, error: null }))
      .catch((err) => !cancelled && setResult({ key: requestKey, data: null, error: err.message }));
    return () => {
      cancelled = true;
    };
  }, [sessionReady, requestKey, year, round]);

  const current = result.key === requestKey;
  const data = current ? result.data : null;
  const dataError = current ? result.error : null;
  const dataLoading = sessionReady && !current;
  const inputError = !validYear
    ? `Year must be between 2018 and ${maxYear}.`
    : !validRound
      ? "Round must be between 1 and 30."
      : null;

  return (
    <div style={{ maxWidth: "1100px", margin: "0 auto", padding: "1.5rem 1.25rem 3rem" }}>
      <PageHeader title="Tyre strategy" subtitle="Select a stint to inspect its compound, lap range and tyre age." />

      {/* ── Controls ──────────────────────────────────────────────────── */}
      <GlassCard style={{ marginBottom: "1rem" }}>
        <div style={{ display: "flex", gap: "12px", alignItems: "flex-end" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
            <label
              style={{
                fontSize: "11px",
                fontWeight: 500,
                color: "var(--color-text-secondary)",
                textTransform: "uppercase",
                letterSpacing: "0.04em",
              }}
            >
              Year
            </label>
            <input
              type="number"
              value={year}
              min={2018}
              max={maxYear}
              aria-label="Season year"
              onChange={(e) => setYear(Number(e.target.value))}
              style={{ width: "90px", fontFamily: "var(--font-mono)", fontSize: "13px" }}
            />
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
            <label
              style={{
                fontSize: "11px",
                fontWeight: 500,
                color: "var(--color-text-secondary)",
                textTransform: "uppercase",
                letterSpacing: "0.04em",
              }}
            >
              Round
            </label>
            <input
              type="number"
              value={round}
              min={1}
              max={30}
              aria-label="Round number"
              onChange={(e) => setRound(Number(e.target.value))}
              style={{ width: "90px", fontFamily: "var(--font-mono)", fontSize: "13px" }}
            />
          </div>
        </div>
      </GlassCard>

      {/* ── Session loading ───────────────────────────────────────────── */}
      {sessionLoading && (
        <ProgressBar message="Loading race laps — the first download can take a minute…" />
      )}

      {/* ── Errors ────────────────────────────────────────────────────── */}
      {(inputError || sessionError || dataError) && (
        <div
          style={{
            padding: "12px 16px",
            background: "var(--color-background-danger)",
            border: "0.5px solid var(--color-border-danger)",
            borderRadius: "var(--border-radius-md)",
            color: "var(--color-text-danger)",
            fontSize: "13px",
            marginBottom: "1rem",
          }}
        >
          {inputError || sessionError || dataError}
        </div>
      )}

      {/* ── Gantt chart ───────────────────────────────────────────────── */}
      {(dataLoading || data) && (
        <GlassCard>
          <p
            style={{
              fontSize: "11px",
              fontWeight: 500,
              textTransform: "uppercase",
              letterSpacing: "0.05em",
              color: "var(--color-text-secondary)",
              margin: "0 0 12px",
            }}
          >
            Pit stops & compound stints ({data?.total_laps ?? "—"} laps)
          </p>

          <StrategyGanttChart
            data={data}
            loading={dataLoading}
            onStintClick={(driver, stint) => setSelected({ driver, stint })}
          />

          {/* ── Selected stint detail panel ───────────────────────────── */}
          {selected && (
            <div
              style={{
                marginTop: "1rem",
                padding: "10px 14px",
                background: "var(--color-background-secondary)",
                borderRadius: "var(--border-radius-md)",
                fontSize: "12px",
                display: "flex",
                gap: "16px",
                flexWrap: "wrap",
              }}
            >
              <span>
                <strong>{selected.driver}</strong>
              </span>
              <span>Compound: {selected.stint.compound}</span>
              <span>
                Laps {selected.stint.start_lap}–{selected.stint.end_lap} (
                {selected.stint.lap_count} laps)
              </span>
              {selected.stint.tyre_life_start != null && (
                <span>
                  Tyre life: {selected.stint.tyre_life_start}–
                  {selected.stint.tyre_life_end}
                </span>
              )}
              <button
                onClick={() => setSelected(null)}
                style={{
                  marginLeft: "auto",
                  border: "none",
                  background: "none",
                  color: "var(--color-text-tertiary)",
                  cursor: "pointer",
                  fontSize: "12px",
                }}
              >
                ✕
              </button>
            </div>
          )}
        </GlassCard>
      )}
    </div>
  );
}
