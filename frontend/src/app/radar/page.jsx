"use client";

import PageHeader from "@/components/ui/PageHeader";
import { useState, useEffect } from "react";
import { Radar, RadarChart, PolarGrid, PolarAngleAxis, PolarRadiusAxis, ResponsiveContainer, Tooltip, Legend } from "recharts";
import { TEAM_COLORS, DRIVERS } from "@/lib/constants";
import { getH2HDrivers, getRadar } from "@/lib/api";
import { readableTextColor } from '@/lib/color';



function GlassCard({ children, style = {} }) {
  return (
    <div
      style={{
        background: "var(--color-background-primary)",
        border: "0.5px solid var(--color-border-tertiary)",
        borderRadius: "var(--border-radius-lg)",
        padding: "1.25rem",
        ...style,
      }}
    >
      {children}
    </div>
  );
}

export default function RadarPage() {
  const [year, setYear] = useState(2024);
  const [driver, setDriver] = useState("VER");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [driverList, setDriverList] = useState(DRIVERS);
  const maxYear = new Date().getUTCFullYear();
  const validYear = Number.isInteger(year) && year >= 2018 && year <= maxYear;

  // Driver list for the chosen season (falls back to a static list).
  useEffect(() => {
    if (!validYear) return undefined;
    let active = true;
    getH2HDrivers(year)
      .then((res) => {
        const codes = (res.drivers || []).map((d) => d.driver);
        if (active && codes.length) {
          setDriverList(codes);
          setDriver((current) => codes.includes(current) ? current : codes[0]);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [year, validYear]);

  useEffect(() => {
    let active = true;

    async function fetchRadar() {
      if (!validYear) {
        setLoading(false);
        setData(null);
        setError(`Season must be between 2018 and ${maxYear}.`);
        return;
      }
      setLoading(true);
      setError(null);
      setData(null);

      try {
        const json = await getRadar(year, driver);
        if (active) {
          setData(json);
        }
      } catch (err) {
        if (active) setError(err.message);
      } finally {
        if (active) setLoading(false);
      }
    }

    fetchRadar();

    return () => {
      active = false;
    };
  }, [year, driver, validYear, maxYear]);

  // Try to use team color for the driver, fallback to a nice energetic color
  const driverColor = data?.team ? TEAM_COLORS[data.team] : "#E10600";
  const gridColor = "#888888";

  return (
    <div style={{ maxWidth: "1000px", margin: "0 auto", padding: "1.5rem 1.25rem 3rem" }}>
      <PageHeader title="Driver radar" subtitle="Compare a driver’s season with the grid across five performance measures." />

      {/* Controls */}
      <GlassCard style={{ marginBottom: "1.5rem" }}>
        <div style={{ display: "flex", gap: "16px", alignItems: "flex-end" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            <label style={{ fontSize: "11px", fontWeight: 600, color: "var(--color-text-secondary)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
              Season
            </label>
            <input
              type="number"
              value={year}
              min={2018}
              max={maxYear}
              aria-label="Season"
              onChange={(e) => setYear(Number(e.target.value))}
              style={{
                width: "100px",
                padding: "8px 12px",
                fontFamily: "var(--font-mono)",
                fontSize: "14px",
                background: "var(--color-background-secondary)",
                border: "1px solid var(--color-border-secondary)",
                borderRadius: "var(--border-radius-md)",
                color: "var(--color-text-primary)"
              }}
            />
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            <label style={{ fontSize: "11px", fontWeight: 600, color: "var(--color-text-secondary)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
              Driver
            </label>
            <select
              value={driver}
              aria-label="Driver"
              onChange={(e) => setDriver(e.target.value)}
              style={{
                width: "120px",
                padding: "8px 12px",
                fontFamily: "var(--font-mono)",
                fontSize: "14px",
                background: "var(--color-background-secondary)",
                border: "1px solid var(--color-border-secondary)",
                borderRadius: "var(--border-radius-md)",
                color: "var(--color-text-primary)"
              }}
            >
              {(driverList.includes(driver) ? driverList : [driver, ...driverList]).map((d) => (
                <option key={d} value={d}>{d}</option>
              ))}
            </select>
          </div>
        </div>
      </GlassCard>

      {/* Errors */}
      {error && (
        <div style={{ padding: "16px", background: "var(--color-background-danger)", color: "var(--color-text-danger)", borderRadius: "var(--border-radius-md)", marginBottom: "1.5rem" }}>
          {error}
        </div>
      )}

      {/* Loading */}
      {loading && (
        <div style={{ display: "flex", justifyContent: "center", padding: "4rem" }}>
          <span style={{ color: "var(--color-text-secondary)", fontSize: "14px" }}>Loading stats for {driver} in {year}...</span>
        </div>
      )}

      {/* Chart */}
      {data && !loading && (
        <div className="radar-grid">
          <GlassCard style={{ height: "500px", display: "flex", flexDirection: "column" }}>
            <h2 style={{ fontSize: "14px", fontWeight: 600, color: "var(--color-text-secondary)", marginBottom: "1rem" }}>
              Performance Profile
            </h2>
            <div style={{ flex: 1, minHeight: 0 }}>
              <ResponsiveContainer width="100%" height="100%">
                <RadarChart cx="50%" cy="50%" outerRadius="75%" data={data.data.filter((m) => m.driverScore != null && m.gridScore != null)}>
                  <PolarGrid stroke="var(--color-border-secondary)" />
                  <PolarAngleAxis 
                    dataKey="subject" 
                    tick={{ fill: "var(--color-text-primary)", fontSize: 12, fontWeight: 500 }} 
                  />
                  <PolarRadiusAxis angle={30} domain={[0, 100]} tick={false} axisLine={false} />
                  
                  <Tooltip 
                    contentStyle={{ 
                      background: "var(--color-background-primary)", 
                      border: "1px solid var(--color-border-secondary)",
                      borderRadius: "var(--border-radius-md)",
                      fontSize: "12px",
                      color: "var(--color-text-primary)",
                      boxShadow: "0 4px 12px rgba(0,0,0,0.5)"
                    }}
                    itemStyle={{ padding: 0 }}
                  />
                  <Legend wrapperStyle={{ fontSize: "12px", paddingTop: "20px" }} />

                  {/* Grid Average Polygon */}
                  <Radar
                    name="Grid Average"
                    dataKey="gridScore"
                    stroke={gridColor}
                    strokeWidth={2}
                    fill={gridColor}
                    fillOpacity={0.15}
                    isAnimationActive={true}
                  />

                  {/* Driver Polygon */}
                  <Radar
                    name={data.driver}
                    dataKey="driverScore"
                    stroke={driverColor || "#fff"}
                    strokeWidth={3}
                    fill={driverColor || "#fff"}
                    fillOpacity={0.4}
                    isAnimationActive={true}
                  />
                </RadarChart>
              </ResponsiveContainer>
            </div>
          </GlassCard>

          {/* Quick Stats Panel */}
          <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
            <GlassCard>
              <div style={{ textAlign: "center", padding: "1rem 0" }}>
                <div style={{ fontSize: "12px", textTransform: "uppercase", letterSpacing: "0.05em", color: "var(--color-text-secondary)", marginBottom: "8px" }}>
                  Overall Rating
                </div>
                <div style={{ fontSize: "48px", fontWeight: 800, color: readableTextColor(driverColor), lineHeight: 1 }}>
                  {data.overall ?? '—'}
                </div>
              </div>
            </GlassCard>

            <GlassCard>
              <h3 style={{ fontSize: "12px", textTransform: "uppercase", letterSpacing: "0.05em", color: "var(--color-text-secondary)", marginBottom: "1rem", borderBottom: "1px solid var(--color-border-secondary)", paddingBottom: "8px" }}>
                Axis Breakdown
              </h3>
              <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
                {data.data.map(metric => (
                  <div key={metric.subject} style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <span style={{ fontSize: "13px", color: "var(--color-text-primary)" }}>{metric.subject}</span>
                    <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                      <span style={{ fontSize: "13px", fontWeight: 600, color: readableTextColor(driverColor) }}>{metric.driverScore ?? '—'}</span>
                      <span style={{ fontSize: "11px", color: "var(--color-text-tertiary)", width: "30px", textAlign: "right" }}>({metric.gridScore ?? '—'})</span>
                    </div>
                  </div>
                ))}
              </div>
            </GlassCard>
          </div>
        </div>
      )}

      {data?.axisNotes && !loading && (
        <GlassCard style={{ marginTop: "1.5rem" }}>
          <h2 style={{ fontSize: "13px", fontWeight: 600, color: "var(--color-text-secondary)", marginBottom: "0.75rem" }}>
            How these scores are calculated
          </h2>
          <p style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginBottom: "0.75rem" }}>
            Simple indices computed from {data.racesCounted} race results in {data.year} — not official ratings.
            Missing axes (—) are excluded. The grid includes all drivers with data on each axis. Source: {data.dataSource}.
          </p>
          <dl style={{ display: "grid", gap: "8px", fontSize: "12px" }}>
            {Object.entries(data.axisNotes).map(([axis, note]) => (
              <div key={axis}>
                <dt style={{ fontWeight: 600, color: "var(--color-text-primary)" }}>{axis}</dt>
                <dd style={{ color: "var(--color-text-secondary)" }}>{note}</dd>
              </div>
            ))}
          </dl>
        </GlassCard>
      )}
    </div>
  );
}
