import { useEffect, useRef, useState } from "react";
import type { EngineClient } from "../lib/engineClient";
import type { EngineStatusPage } from "../types/contract";
import { appendPage, interpretRuns, type Change, type Overview } from "../lib/statusStrip";
import { InlineHelp } from "./InlineHelp";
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

const colors = { ECO: "#15805f", POWER: "#ac5500", Uncertain: "#687483" };
const link = { padding: 0, border: 0, background: "none", color: "var(--link)", cursor: "pointer", fontSize: 12 };
const caption = { fontSize: 11, color: "var(--text-secondary)" };

export function EngineStatus({ source, children, window: [start, end], fullEnd, navigate, startLocal, tz }: Props) {
  const [enabled, enable] = useState(false);
  const lastSelection = useRef<string | undefined>(undefined);
  const [view, setView] = useState<Overview>();
  const [detail, setDetail] = useState<EngineStatusPage>();
  const [notice, setNotice] = useState("");
  const [hover, setHover] = useState<Change>();
  const [width, setWidth] = useState(0);
  const track = useRef<HTMLDivElement>(null);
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

  function time(t: number, includeZone = true) {
    const local = startLocal && view?.timeSource === "gps" ? clockAt(startLocal, t) : null;
    return local ? local.slice(11) + (includeZone && tz ? " " + tz : "") : into(t);
  }

  function failed() {
    setView(undefined);
    setDetail(undefined);
    lastSelection.current = undefined;
    setNotice("Evidence unavailable. Check the recording and retry.");
  }

  async function toggle(on: boolean) {
    const id = ++generation.current;
    setHover(undefined);
    enable(on);
    setView(undefined);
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
          lastSelection.current = undefined;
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
      // A token binds the recording version and endpoint. Never restore by list index.
      const previous = overview.changes.find(c => c.selection === lastSelection.current);
      lastSelection.current = undefined;
      if (previous) await select(previous, false);
    } catch {
      if (id === generation.current) failed();
    }
  }

  async function select(change: Change, focus = true) {
    lastSelection.current = undefined;
    const id = ++generation.current;
    setDetail(undefined);
    setNotice("Reading native samples…");
    try {
      const page = await client.engineStatusSamples(flightId, { selection: change.selection });
      if (id !== generation.current) return;
      if (page.samples.length !== 2 || page.samples[1].selection !== change.selection) return failed();
      lastSelection.current = change.selection;
      setDetail(page);
      setNotice("");
      if (focus) navigate(Math.max(0, change.before - 10), Math.min(fullEnd, change.at + 10));
    } catch (error) {
      if (id !== generation.current) return;
      if (error && typeof error === "object" && "code" in error && error.code === "NOT_FOUND") return failed();
      setNotice("Could not read the samples. Select the change again to retry.");
    }
  }

  const pct = (t: number) => 100 * (t - start) / (end - start);
  const describe = (c: Change) => c.interpretation ?? "Ambiguous";
  const selected = detail && view?.changes.find(c => c.selection === detail.samples[1].selection);
  const visible = view?.changes.filter(c => c.at >= start && c.at <= end).sort((a,b) => a.at - b.at) ?? [];

  return <div>
    <div style={{ ...caption, display: "flex", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
      <label><input type="checkbox" checked={enabled} onChange={e => void toggle(e.target.checked)} /> ECO/POWER mode</label>
      <InlineHelp id="timeline.engine_mode" />
      {notice && <span role="status">{notice}</span>}
    </div>
    {ready && <>
      {/* Same plot insets as ChannelTimeline. Unobserved intervals stay gray. */}
      <div style={{ position: "relative", margin: "6px 24px 0 32px" }}>
        <div ref={track} role="group" aria-label="Engine mode transitions" title="Uncertain"
          style={{ height: 30, position: "relative", overflow: "hidden",
            borderRadius: 4, background: colors.Uncertain }}>
          {view.spans.map((s, i) => {
            if (!s.inferred || s.end < start || s.start > end) return null;
            const left = Math.max(0, pct(s.start));
            const size = Math.min(100, pct(s.end)) - left;
            return <div key={i} title={s.inferred} style={{ position: "absolute", left: left+"%", width: size+"%",
              height: 30, lineHeight: "30px", textAlign: "center", fontSize: 12, fontWeight: 600,
              background: colors[s.inferred], color: "white", overflow: "hidden" }}>
              {size * width / 100 >= (s.inferred === "POWER" ? 60 : 40) && s.inferred}
            </div>;
          })}
          {/* Divide close targets at their midpoint without changing painted intervals. */}
          {visible.map((c, i) => {
            const x = pct(c.at);
            const radius = 1400 / (width || 1);
            const left = Math.max(x - radius, i ? (x + pct(visible[i-1].at))/2 : 0);
            const right = Math.min(x + radius, visible[i+1] ? (x + pct(visible[i+1].at))/2 : 100);
            const label = time(c.at) + " · " + describe(c);
            return <button type="button" key={c.selection} aria-label={label} title=""
              onPointerEnter={() => setHover(c)} onPointerLeave={() => setHover(undefined)}
              onFocus={() => setHover(c)} onBlur={() => setHover(undefined)}
              onKeyDown={e => { if (e.key === "Escape") setHover(undefined); }}
              aria-pressed={selected === c} onClick={() => { setHover(undefined); void select(c); }}
              style={{ position: "absolute", left: left+"%", width: (right-left)+"%", top: 0, height: "100%",
                minWidth: 0, padding: 0, border: 0, background: "transparent", cursor: "pointer", outlineOffset: -3 }}
            />;
          })}
        </div>
        {hover && visible.includes(hover) && <div aria-hidden="true" style={{ position: "absolute", bottom: "100%",
          left: "50%", transform: "translateX(-50%)", pointerEvents: "none", background: "var(--panel)",
          border: "1px solid var(--border)", borderRadius: 4, padding: "4px 8px", fontSize: 12,
          width: "max-content", maxWidth: "100%", zIndex: 2 }}>{time(hover.at)} · {describe(hover)}</div>}
      </div>
      <div style={{ ...caption, display: "flex", justifyContent: "center", gap: 14, marginBlock: 4 }}>
        {Object.entries(colors).map(([name, color]) => <span key={name}>
          <span style={{ display: "inline-block", background: color, width: 9, height: 9, borderRadius: 2 }} /> {name}
        </span>)}
      </div>
    </>}
    {children}
    {detail && <details key={detail.samples[1].selection} style={{ ...caption, overflowX: "auto" }}>
      <summary style={{ ...link, marginTop: 6 }}>Recorded change · {time(detail.samples[0].elapsed_s)} → {time(detail.samples[1].elapsed_s)}{selected && <> · {describe(selected)}</>} · View evidence</summary>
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
