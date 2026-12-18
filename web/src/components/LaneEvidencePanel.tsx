import { useEffect, useState } from "react";
import type { LaneEvidence, LaneSamples } from "../types/contract";
import { clockAt, into } from "../lib/timeLabel";
import { laneLabel, laneEvidenceText } from "../lib/flightFacts";
import { EngineRpcError, type EngineClient } from "../lib/engineClient";

interface Props {
  evidence: LaneEvidence;
  startLocal?: string | null;
  tz?: string | null;
  select: (index: number, lastIndex?: number) => void;
  openWindow: () => void;
}

const link = { border: 0, padding: 0, background: "none", cursor: "pointer",
  color: "var(--link)", fontSize: 11, textDecoration: "underline" };

export function LaneEvidencePanel({ evidence, startLocal, tz, select, openWindow }: Props) {
  const observations = evidence.intervals.map((x, index) => ({ x, index }));
  // Intervals are chronological. The closest opposite-lane starts must be
  // adjacent. Keep the earliest tie and preserve the original chart indices.
  let first = 0;
  let closest = Infinity;
  for (let i = 1; i < observations.length; i++) {
    const prev = observations[i - 1].x;
    const next = observations[i].x;
    const gap = next.elapsed_s - prev.elapsed_s;
    if (prev.lane_off !== next.lane_off && gap < closest) {
      first = i - 1;
      closest = gap;
    }
  }
  const last = Number.isFinite(closest) ? first + 1 : first;
  const primary = observations.slice(first, last + 1);
  const additional = observations.filter(({ index }) => index < first || index > last);
  const summary = evidence.outcome === "both" ? "Both lanes detected"
    : evidence.outcome === "one" ? "One lane detected"
    : evidence.outcome === "none" ? "No check found" : laneEvidenceText(evidence).replace(/^can/, "Can");
  function row({ x, index }: typeof observations[number]) {
    const local = startLocal && x.start_utc ? clockAt(startLocal, x.elapsed_s) : null;
    const time = local ? local.slice(11) + (tz ? " " + tz : "") : into(x.elapsed_s);
    const duration = x.duration_s > 0 ? " · ~" + Number(x.duration_s.toFixed(2)) + " s" : "";
    return <button key={index} type="button" onClick={() => select(index)}
      title={laneLabel(x)}
      style={{ ...link, display: "flex", flexWrap: "wrap", width: "100%", justifyContent: "space-between",
        gap: 4, padding: "6px 0", borderTop: "1px solid var(--border)", textDecoration: "none", fontSize: 12 }}>
      <span style={{ textDecoration: "underline" }}>Lane {x.lane_off} off</span>
      <span style={{ fontVariantNumeric: "tabular-nums", color: "var(--text-secondary)" }}>
        {time}{duration} · {Math.round(x.rpm_median).toLocaleString("en-US")} RPM
      </span>
    </button>;
  }
  return <section aria-label="Lane A/B check" style={{ alignSelf: "start", minWidth: 0, background: "var(--panel)",
    borderRadius: 10, padding: "12px 14px", fontSize: 12, lineHeight: 1.45, color: "var(--text-secondary)" }}>
    <div style={{ fontWeight: 600, color: "var(--text-primary)", marginBottom: 4 }}>Lane A/B check</div>
    <div style={{ marginBottom: 6 }}>{summary}.</div>
    {primary.map(row)}
    {additional.length > 0 && <details>
      <summary style={{ cursor: "pointer" }}>Additional observations ({additional.length})</summary>
      {additional.map(row)}
    </details>}
    <div style={{ margin: "6px 0", fontSize: 11 }}>Detection does not establish that the check passed.</div>
    <details style={{ fontSize: 11, marginBottom: 6 }}>
      <summary style={{ cursor: "pointer" }}>How to read the evidence</summary>
      Lane A off is reported by B, and lane B off by A. Bit 19 indicates missing data from the opposite lane.
      Durations are approximate. The run-up band gives context only.
      {additional.length > 0 && primary.length === 2 && " The closest A and B start times are shown together."}
      {observations.map(({ x, index }) => <div key={index}>
        {into(x.elapsed_s)} · Lane {x.lane_off} · {x.in_runup_band ? "Within" : "Outside"} run-up RPM band
      </div>)}
    </details>
    <button type="button" style={link} onClick={() => observations.length ? select(first, last) : openWindow()}>
      View evidence ↑
    </button>
  </section>;
}

interface SamplesProps {
  client: Pick<EngineClient, "laneSamples">;
  flightId: string;
  range: readonly [number, number];
}

export function LaneSamplesPanel({ close, ...source }: SamplesProps & { close: () => void }) {
  return <section aria-label="Recorded lane samples" style={{ flexShrink: 0, minWidth: 0, background: "var(--panel)", borderRadius: 10, padding: "12px 14px" }}>
    <button type="button" onClick={close} style={link}>Close samples</button>
    <SamplePage key={source.range.join("/")} {...source} />
  </section>;
}

function sampleError(error: unknown): string {
  if (error instanceof EngineRpcError) {
    if (error.code === "NOT_FOUND") return "Recording unavailable. Reconnect and sync.";
    if (error.code === "BAD_PARAMS") return "Invalid sample window. Select another time range.";
  }
  return "Could not load samples. Close and reopen the table to retry.";
}

function SamplePage({ client, flightId, range }: SamplesProps) {
  const [offset, setOffset] = useState(0);
  const [loaded, setLoaded] = useState<{ offset: number; data: LaneSamples | string }>();
  const page = loaded?.offset === offset ? loaded.data : undefined;
  useEffect(() => {
    let current = true;
    client.laneSamples(flightId, Math.max(0, range[0]), range[1], offset).then(
      result => { if (current) setLoaded({ offset, data: result }); },
      (error: unknown) => { if (current) setLoaded({ offset, data: sampleError(error) }); },
    );
    return () => { current = false; };
  }, [client, flightId, range, offset]);
  if (typeof page === "string") return <p role="status">{page}</p>;
  if (!page) return <p role="status">Loading samples…</p>;
  if (!page.samples.length) return <p>No recorded samples in this window.</p>;
  const next = offset + page.samples.length;
  return <div style={{ maxHeight: 230, overflow: "auto" }}>
    <button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 200))}>Previous</button>
    {" "}{offset + 1}–{next} of {page.total}{" "}
    <button disabled={next >= page.total} onClick={() => setOffset(next)}>Next</button>
    <table>
      <caption>Recorded samples · {range[0].toFixed(1)}–{range[1].toFixed(1)} s · device status in hexadecimal · — unavailable</caption>
      <thead><tr>{["Elapsed (s)", "RPM", "A (V)", "B (V)", "A status", "B status"].map(h => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{page.samples.map((s, i) => <tr key={i}>
        {[s.elapsed_s.toFixed(3), s.rpm, s.volts_a, s.volts_b, s.A, s.B].map((v, j) => <td key={j}>{v ?? "—"}</td>)}
      </tr>)}</tbody>
    </table>
  </div>;
}
