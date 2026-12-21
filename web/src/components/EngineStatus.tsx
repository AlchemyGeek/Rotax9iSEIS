import { useEffect, useRef, useState } from "react";
import type { EngineClient } from "../lib/engineClient";
import type { EngineStatusPage } from "../types/contract";
import { appendPage, spanAt, interpretRuns, clusters, type Change, type Overview } from "../lib/statusStrip";
import { clockAt, into } from "../lib/timeLabel";

export interface StatusSource {
  client: Pick<EngineClient, "engineStatusSamples">;
  flightId: string;
}
interface Props {
  source?: StatusSource;
  window: [number, number];
  fullEnd: number;
  navigate: (start: number, end: number) => void;
  startLocal?: string | null;
  tz?: string | null;
  children: React.ReactNode;
}

const link = { padding: 0, border: 0, background: "none", color: "var(--link)", cursor: "pointer", fontSize: 12 };
const caption = { fontSize: 11, color: "var(--text-secondary)" };

export function EngineStatus({ source, children, window: [start, end], fullEnd, navigate, startLocal, tz }: Props) {
  const [enabled, enable] = useState(false);
  const [infer, setInfer] = useState(false);
  const [view, setView] = useState<Overview>();
  const [detail, setDetail] = useState<EngineStatusPage>();
  const [notice, setNotice] = useState("");
  const [group, setGroup] = useState<Change[]>([]);
  const [width, setWidth] = useState(0);
  const track = useRef<HTMLDivElement>(null);
  const cursor = useRef<HTMLDivElement>(null);
  const readout = useRef<HTMLSpanElement>(null);
  const generation = useRef(0);
  const ready = enabled && view && end > start;

  useEffect(() => () => { generation.current++; }, []);
  useEffect(() => {
    if (!ready || !track.current) return;
    const resize = new ResizeObserver(entries => setWidth(entries[0].contentRect.width));
    resize.observe(track.current);
    return () => resize.disconnect();
  }, [ready]);

  if (!source) return children;
  const { client, flightId } = source;

  function time(t: number) {
    const local = startLocal && view?.timeSource === "gps" ? clockAt(startLocal, t) : null;
    return local ? local.slice(11) + (tz ? " " + tz : "") : into(t);
  }

  function failed() {
    setView(undefined);
    setDetail(undefined);
    setGroup([]);
    setNotice("Evidence unavailable. Check the recording and retry.");
  }

  async function toggle(on: boolean) {
    const id = ++generation.current;
    enable(on);
    setInfer(false);
    setView(undefined);
    setGroup([]);
    setDetail(undefined);
    setNotice(on ? "Reading recorded status…" : "");
    if (!on) return;
    const overview: Overview = { spans: [], changes: [], lastOrdinal: 0 };
    let cursor: string | undefined;
    try {
      do {
        const page = await client.engineStatusSamples(flightId, { cursor });
        if (id !== generation.current) return;
        if (!page.supported) {
          setNotice(page.reason === "build" ? "Unsupported or unknown SkyView build." :
            "No compatible engine status evidence in this recording.");
          return;
        }
        overview.timeSource = page.time_source;
        const last = overview.lastOrdinal;
        appendPage(overview, page.samples);
        if (page.next_cursor && last === overview.lastOrdinal) throw new Error("Non-advancing page");
        cursor = page.next_cursor ?? undefined;
      } while (cursor);
      interpretRuns(overview.spans);
      overview.spans.sort((a, b) => a.start - b.start);
      setView(overview);
      setNotice("");
    } catch {
      if (id === generation.current) failed();
    }
  }

  async function select(change: Change) {
    const id = ++generation.current;
    setGroup([]);
    setDetail(undefined);
    setNotice("Reading native samples…");
    try {
      const page = await client.engineStatusSamples(flightId, { selection: change.selection });
      if (id !== generation.current) return;
      if (page.samples.length !== 2 || page.samples[1].selection !== change.selection) return failed();
      setDetail(page);
      setNotice("");
      navigate(Math.max(0, change.before - 10), Math.min(fullEnd, change.at + 10));
    } catch (error) {
      if (id !== generation.current) return;
      if (error && typeof error === "object" && "code" in error && error.code === "NOT_FOUND") return failed();
      setNotice("Could not read the samples. Select the change again to retry.");
    }
  }

  const pct = (t: number) => 100 * (t - start) / (end - start);
  const tick = (c: Change) => c.state === "set" ? "↑" : "↓";
  const describe = (c: Change) => tick(c) + " " + c.state +
    (infer ? " · " + (c.interpretation ?? "Ambiguous") : "");
  const selected = detail && view?.changes.find(c => c.selection === detail.samples[1].selection);
  function move(e: React.PointerEvent) {
    if (!track.current || !cursor.current || !readout.current || !view) return;
    const rect = track.current.getBoundingClientRect();
    const dx = e.clientX - rect.left;
    const t = start + dx / (rect.width || 1) * (end - start);
    const inside = rect.width > 0 && dx >= 0 && dx <= rect.width;
    cursor.current.hidden = !inside;
    cursor.current.style.left = dx + "px";
    const span = spanAt(view.spans, t);
    const mode = infer && span ? (span.inferred ? " · Inferred " + span.inferred : " · Ambiguous") : "";
    readout.current.textContent = inside ? time(t) + " · " + (span?.state ?? "unknown") + mode : "";
  }

  return <div onPointerMove={move} onPointerLeave={() => {
    if (cursor.current) cursor.current.hidden = true;
    if (readout.current) readout.current.textContent = "";
  }}>
    <div style={{ ...caption, display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
      <label><input type="checkbox" checked={enabled} onChange={e => void toggle(e.target.checked)} /> Experimental · engine status bit 1</label>
      {notice && <span role="status">{notice}</span>}
      {ready && <label><input type="checkbox" checked={infer} onChange={e => {
        setInfer(e.target.checked);
        if (readout.current) readout.current.textContent = "";
      }} /> Infer engine mode</label>}
      {ready && <><span>↑ Set · ↓ Clear · Hatched: unknown</span><span className="mono" ref={readout} /></>}
    </div>
    {ready && <>
      <div style={caption}>{infer ? <>
        <strong>Experimental inference · No manufacturer validation.</strong>{" "}
        Solid runs show inferred ECO (set) or POWER (clear) only for complete cycles.
        Dashed runs are ambiguous. {view.laneGap && "Lane data loss leaves gaps. "}
      </> : "Recorded bit only. "}Hardware, source lane and freshness unverified.</div>
      {/* Match the existing ChannelTimeline grid insets. */}
      <div ref={track} style={{ margin: "6px 24px 0 32px", height: 28, position: "relative", overflow: "hidden",
        background: "repeating-linear-gradient(135deg,var(--panel-control) 0 3px,var(--border) 3px 4px)" }}>
        {view.spans.map((s, i) => s.end < start || s.start > end ? null :
          <div key={i} style={{ position: "absolute", left: pct(s.start)+"%", width: (pct(s.end)-pct(s.start))+"%",
            minWidth: 2, height: 28, background: "var(--panel-control)" }}>
            <div style={{ marginTop: s.state === "set" ? 4 : 20, height: 4,
              color: s.state === "set" ? "var(--text-primary)" : "var(--text-secondary)",
              background: infer && !s.inferred
                ? "repeating-linear-gradient(90deg,currentColor 0 4px,transparent 4px 7px)" : "currentColor" }} />
          </div>)}
        {width > 0 && clusters(view.changes, start, end, width).map(g =>
          <button type="button" key={g[0].selection}
            aria-label={g.length === 1 ? time(g[0].at)+" "+describe(g[0]) : g.length+" nearby changes"}
            style={{ ...link, position: "absolute", left: "clamp(0px, calc("+pct(g[0].at)+"% - 12px), calc(100% - 24px))",
              background: "var(--panel)", border: "1px solid var(--border)", top: 2, height: 24, minWidth: 24, borderRadius: 6 }}
            onClick={() => g.length === 1 ? void select(g[0]) : setGroup(g)}>
            {g.length === 1 ? tick(g[0]) : g.length}
          </button>)}
        <div ref={cursor} hidden style={{ position: "absolute", height: 28, borderLeft: "1px solid var(--text-primary)", pointerEvents: "none" }} />
      </div>
      {view.changes.length > 0 ? <div style={caption}>
        <label>{group.length ? "Nearby changes" : "All changes"}{" "}
          <select value="" onChange={e => {
            if (e.target.value) void select((group.length ? group : view.changes)[Number(e.target.value)]);
          }}>
            <option value="">Select a change ({group.length || view.changes.length})</option>
            {(group.length ? group : view.changes).map((c, i) =>
              <option key={c.selection} value={i}>{time(c.at)} · {describe(c)}</option>)}
          </select>
        </label>
        {group.length > 0 && <button type="button" style={link} onClick={() => setGroup([])}>All changes</button>}
      </div> : <small>{view.spans.length ? "No adjacent bit changes recorded." : "No usable status samples."}</small>}
    </>}
    {children}
    {detail && <details key={detail.samples[1].selection} style={{ ...caption, overflowX: "auto" }}>
      <summary style={{ ...link, marginTop: 6 }}>Recorded change · {time(detail.samples[0].elapsed_s)} → {time(detail.samples[1].elapsed_s)}{infer && selected && <> · {selected.interpretation ?? "Ambiguous"}</>} · View evidence</summary>
      Timeline time can differ from recorded GPS. CSV records skip blank lines. Exact switching time is unknown.
      <table style={{ overflowWrap: "anywhere" }}>
        <thead><tr><th>Recorded field</th><th>Previous</th><th>First changed</th></tr></thead>
        <tbody>
          {["Bit 1", "Elapsed (s)", "Session time (s)", "Recorded GPS", "CSV record", "Line after header", "Status (hex)", "RPM", "Throttle (%)", "MAP (inHg)", "Flow (US gal/h)", "Lane A / B (hex)", detail.egt_unit ? "EGT 1–4 (°"+detail.egt_unit+", "+(detail.egt_unit_source ?? "source unknown")+")" : "EGT 1–4 (unit unknown)"].map((field,i) =>
            <tr key={field}><th>{field}</th>{detail.samples.map(s =>
              <td key={s.ordinal} className="mono">{[s.state, s.elapsed_s.toFixed(3), s.session_s, s.recorded_gps, s.source_record, s.ordinal, s.raw, s.rpm, s.throttle, s.map_inhg, s.flow_gph,
                s.lanes?.map(w => w == null ? "—" : w.toString(16).padStart(8,"0").toUpperCase()).join(" / "),
                s.egt?.map(v => v ?? "—").join(" / ")][i] ?? "—"}</td>)}</tr>)}
        </tbody>
      </table>
    </details>}
  </div>;
}
