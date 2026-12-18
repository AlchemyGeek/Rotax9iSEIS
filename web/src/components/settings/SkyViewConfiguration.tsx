import { useEffect, useState } from "react";
import { getEngineClient, type ConfigView } from "../../lib/engineClient";
import type { ConfigGroup } from "../../types/contract";

const client = getEngineClient();
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const rowStyle = { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10, marginBlock: 10 } as const;

function localInput(utc?: string) {
  if (!utc) return "";
  const date = new Date(utc);
  return new Date(+date - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function utc(local: string) {
  if (!local) return null;
  const date = new Date(local);
  if (localInput(date.toISOString()) !== local) throw new Error("Check the local export time.");
  return date.toISOString();
}

function slots(def?: ConfigGroup["configurations"][number]) {
  return new Map(def?.assignments.map(a => [a.block + "/" + a.slot, a]));
}

function label(def: ConfigGroup["configurations"][number]) {
  const senders = def.assignments.filter(a => a.slot.startsWith("c37_") &&
    a.sensor?.function === "PRESSURE" && a.sensor.names.includes("FUEL"));
  const blocked = def.problems.some(code => code !== "UNKNOWN_SENSOR_ID");
  return def.config_id.slice(0, 10) + (blocked || senders.length !== 1 ? " · unresolved" :
    senders[0].sensor?.differential ? " · DIFF" : " · Plain entry");
}

export function SkyViewConfiguration() {
  const [view, setView] = useState<ConfigView>();
  const [index, setIndex] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [choice, setChoice] = useState("");
  const [message, setMessage] = useState("");
  useEffect(() => {
    let live = true;
    if (client.aircraftConfig) client.aircraftConfig().then(v => { if (live) setView(v); })
      .catch(() => { if (live) setError("Could not load SkyView configuration."); });
    return () => { live = false; };
  }, []);
  const group = view?.groups[index];
  if (!group) return error ? <p role="alert">{error}</p> : null;
  const defs = group.configurations;
  const byKey = (key: string) => defs.find(d => d.config_id === key);
  const observations = [...group.observations].sort((a, b) =>
    (a.exported_at ?? "~").localeCompare(b.exported_at ?? "~"));
  async function change(params: Record<string, unknown>, files?: File[]) {
    if (!group || busy) return;
    setError(""); setBusy(true); setMessage("");
    try {
      if (files && (files.length !== 2 || !["dfg", "sfg"].every(ext => files.some(f => f.name.toLowerCase().endsWith("." + ext)))))
        throw new Error("Select one DFG and one SFG from the same export.");
      if (files?.some(f => f.size > 4194304)) throw new Error("Choose files up to 4 MiB each.");
      if (params.localTime !== undefined) {
        params.exported_at = utc(String(params.localTime));
        delete params.localTime;
      }
      const uploads = files && await Promise.all(files.map(async file => ({ filename: file.name, content: await file.arrayBuffer() })));
      const result = await client.aircraftConfig({ ...params, aircraft_idents: group.aircraft_idents }, uploads);
      setView(result);
      setIndex(Math.max(0, result.groups.findIndex(g => JSON.stringify(g.aircraft_idents) === JSON.stringify(group.aircraft_idents))));
      setSelected([]); setChoice(""); setMessage("Configuration saved. Recording assessments refreshed.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update configuration.");
    } finally { setBusy(false); }
  }

  return <section style={{ padding: 16, marginBottom: 16, fontSize: 13, borderRadius: 10, background: "var(--panel)", border: "1px solid var(--border)" }}>
    <h3 style={{ marginTop: 0 }}>SkyView configuration</h3>
    <p>Choose USER_CONFIG.dfg and SENSOR_CONFIG.sfg from one export. Only engine and sensor settings are kept. Times use {zone}.</p>
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    <fieldset disabled={busy} style={{ border: 0, padding: 0, minWidth: 0 }}>
      {view && view.groups.length > 1 && <label>Aircraft <select value={index} onChange={e => {
        setIndex(Number(e.target.value)); setSelected([]); setChoice(""); setMessage(""); setError("");
      }}>{view.groups.map((g, i) => <option key={i} value={i}>{g.aircraft_idents.join(", ") || "Unidentified"}</option>)}</select></label>}
      <form key={index} style={rowStyle} onSubmit={e => {
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        void change({ action: "import", localTime: data.get("when") }, data.getAll("pair") as File[]);
      }}>
        <input aria-label="SkyView export files" name="pair" type="file" multiple required accept=".dfg,.sfg" />
        <label>Export time (optional) <input name="when" type="datetime-local" /></label>
        <button type="submit">Add configuration…</button>
      </form>
      {group.recordings.some(r => !r.pressure) && <p>Run Sync to refresh older recordings before assigning them.</p>}
      {defs.map(def => <details key={def.config_id} style={{ paddingBlock: 6 }}>
        <summary>{label(def)} · {def.assignments.length} inputs {def.problems.join(" · ")}</summary>
        {label(def).endsWith("Plain entry") && group.recordings.some(r => r.pressure?.requires_manifold) &&
          <p>Check the SkyView DIFF setting. The engine profile requires manifold-relative fuel pressure.</p>}
        {def.assignments.map(a => <div key={a.block + a.slot}>{a.block}/{a.slot} · {a.sensor_id ?? a.sensor?.function ?? "Unknown sensor"} {a.sensor?.names.join(" / ")}</div>)}
        <button onClick={() => { if (window.confirm("Remove this configuration, its observations and its assignments?")) void change({ action: "remove", config_id: def.config_id }); }}>Remove configuration</button>
      </details>)}
      {observations.map((o, i) => {
        const previous = observations[i - 1];
        const before = slots(byKey(previous?.config_id));
        const after = slots(byKey(o.config_id));
        const changed = [...new Set([...before.keys(), ...after.keys()])].filter(k => JSON.stringify(before.get(k)) !== JSON.stringify(after.get(k)));
        return <form key={`${o.observation_id}:${o.exported_at ?? ""}`} style={rowStyle} onSubmit={e => {
          e.preventDefault();
          void change({ action: "date", observation_id: o.observation_id, localTime: new FormData(e.currentTarget).get("time") });
        }}>
          <label>{o.config_id.slice(0, 10)} <input aria-label="Edit export time" type="datetime-local" name="time" defaultValue={localInput(o.exported_at)} /></label>
          <button>Save time</button>
          {o.exported_at && previous && previous.exported_at !== o.exported_at && <span>{changed.length ? "Changed inputs: " + changed.join(", ") : "Same inputs"}</span>}
        </form>;
      })}
      {defs.length > 0 && <>
        <p>Recordings before the first dated export stay unknown until assigned. Select individual recordings or a range. Later imports stay outside that selection.</p>
        <div style={rowStyle}>
          <select aria-label="Configuration to assign" value={choice} onChange={e => setChoice(e.target.value)}>
            <option value="">Choose configuration</option>
            {defs.map(d => <option key={d.config_id} value={d.config_id}>{label(d)}</option>)}
          </select>
          <button disabled={!choice || !selected.length} onClick={() => void change({ action: "assign", config_id: choice, flight_ids: selected })}>Assign selected ({selected.length})</button>
          <button disabled={!selected.length} onClick={() => void change({ action: "assign", flight_ids: selected })}>Reset to automatic</button>
          <button disabled={selected.length !== 2} onClick={() => {
            const ids = group.recordings.map(r => r.flight_id);
            const bounds = selected.map(id => ids.indexOf(id));
            setSelected(group.recordings.slice(Math.min(...bounds), Math.max(...bounds) + 1).filter(r => r.pressure).map(r => r.flight_id));
          }}>Select between two</button>
        </div>
        <div style={{ maxHeight: 300, overflow: "auto" }}>
          {group.recordings.map(r => {
            const assessment = r.pressure?.assessment;
            return <label key={r.flight_id} style={rowStyle}>
              <input type="checkbox" disabled={!r.pressure} checked={selected.includes(r.flight_id)} onChange={e => setSelected(e.target.checked ?
                [...selected, r.flight_id] : selected.filter(id => id !== r.flight_id))} />
              {r.date.replace("T", " ")} {r.recorded ? "UTC" : "(estimated)"} · {r.flight_id.slice(0, 8)}
              <strong>{assessment?.applicability ?? "Sync needed"}</strong>
              {assessment?.config_id?.slice(0, 10)} {assessment?.state}
            </label>;
          })}
        </div>
      </>}
    </fieldset>
  </section>;
}
