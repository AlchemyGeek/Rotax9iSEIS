import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { NavShell } from "../components/NavShell";
import { EChartBase } from "../components/EChartBase";
import { SeverityBadge } from "../components/SeverityBadge";
import { EngineRpcError, getEngineClient } from "../lib/engineClient";
import {
  allHiddenLine, casStripOption, emptySentence, groupRules, limitChartOption, occurrenceHref, ruleCounts, ruleMatches,
  tachExtent, unplacedLine, visibleOccurrences,
} from "../lib/eventsPage";
import type { EventRule, RuleOccurrences } from "../types/contract";

const client = getEngineClient();

// Spec 09 v0.24 §12.5 / Spec 03 v0.42 §5.11 — Events: where every
// occurrence of each limit or alert sits across the flights. One card per
// rule with an occurrence, in severity groups (the engine's order); a
// limit's card plots each occurrence's peak against Tach time with the OM
// figure or figures drawn, a CAS alert's card is a tick strip. A view over
// events that already exist: no trend, reference or verdict.

const SECONDARY: React.CSSProperties = { fontSize: 13, color: "var(--text-secondary)" };
const QUIET: React.CSSProperties = { fontSize: 12, color: "var(--text-tertiary)" };

export function Events() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const wanted = params.get("rule");
  const [data, setData] = useState<RuleOccurrences | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [noWorkspace, setNoWorkspace] = useState(false);
  // §12.5.5: on by default, remembered per workspace.
  const [showFiltered, setShowFiltered] = useState(true);
  const cardRefs = useRef<Record<string, HTMLElement | null>>({});

  useEffect(() => {
    let cancelled = false;
    client.listRuleOccurrences()
      .then((d) => { if (!cancelled) setData(d); })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof EngineRpcError && err.code === "NO_ACTIVE_WORKSPACE") setNoWorkspace(true);
        else if (err instanceof EngineRpcError) setLoadError(err.message);
        else setOffline(true);
      })
      .finally(() => !cancelled && setLoading(false));
    client.getWorkspaceSettings()
      .then((s) => { if (!cancelled) setShowFiltered(s.events_show_filtered !== false); })
      .catch(() => { /* no workspace or offline: the default */ });
    return () => { cancelled = true; };
  }, []);

  // §12.5.9: opened at a rule's card (or a target's first card).
  useEffect(() => {
    if (!data || !wanted) return;
    const first = data.rules.find((r) => ruleMatches(r, wanted));
    if (first) cardRefs.current[first.rule_id]?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }, [data, wanted]);

  async function toggleShowFiltered() {
    const next = !showFiltered;
    setShowFiltered(next);
    try {
      const settings = await client.getWorkspaceSettings();
      await client.saveWorkspaceSettings({ ...settings, events_show_filtered: next });
    } catch {
      // Offline: the control still works for this visit.
    }
  }

  const groups = useMemo(() => (data ? groupRules(data.rules) : []), [data]);
  const extent = useMemo(() => (data ? tachExtent(data) : null), [data]);
  const anyFiltered = !!data?.rules.some((r) => r.suppressed_count > 0);

  return (
    <NavShell>
      <div style={{ flexGrow: 1, overflowY: "auto", padding: "24px 28px", display: "flex", flexDirection: "column", gap: 18, maxWidth: 1100 }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 16, flexWrap: "wrap" }}>
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700 }}>
            Events{loading && <span style={{ ...QUIET, fontSize: 13, fontWeight: 400 }}> · loading…</span>}
          </h1>
          {data && data.rules.length > 0 && (
            <label data-testid="show-filtered" title="Occurrences your limit filters hide, drawn hollow"
              style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer", fontSize: 12, color: "var(--text-secondary)", marginLeft: "auto" }}>
              <input type="checkbox" checked={showFiltered} onChange={() => void toggleShowFiltered()} />
              Show filtered{!anyFiltered && <span style={QUIET}> (no filter hides any)</span>}
            </label>
          )}
        </div>
        <div style={QUIET}>
          Every occurrence of each limit and alert across your flights, at the reading against the OM figure. Trends shows what is changing; this page only shows where each one happened.
        </div>

        {loadError && (
          <div role="alert" style={{ fontSize: 13, color: "var(--severity-warning)", lineHeight: 1.5 }}>
            Couldn't load the events.
            <div className="mono" style={{ fontSize: 13, color: "var(--text-tertiary)", marginTop: 4 }}>{loadError}</div>
          </div>
        )}
        {offline && <div data-testid="events-offline" style={SECONDARY}>The analysis engine isn't reachable, so there is nothing to list.</div>}
        {noWorkspace && (
          <div data-testid="events-no-workspace" style={SECONDARY}>
            No workspace yet. Create one from the workspace menu at the top; its flights' events are listed here.
          </div>
        )}
        {data && data.rules.length === 0 && (
          <div data-testid="events-empty" style={SECONDARY}>{emptySentence(data.flights_total)}</div>
        )}

        {data && groups.map((g) => (
          <section key={g.group} data-testid="events-group" data-group={g.group} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <h2 style={{ margin: 0, fontSize: 13, fontWeight: 700, letterSpacing: 0.5, color: "var(--text-secondary)" }}>{g.heading}</h2>
            {g.rules.map((r) => (
              <RuleCard key={r.rule_id} rule={r} data={data} showFiltered={showFiltered} extent={extent}
                highlighted={ruleMatches(r, wanted)}
                cardRef={(el) => { cardRefs.current[r.rule_id] = el; }}
                onOpen={(i) => navigate(occurrenceHref(r.occurrences[i]))} />
            ))}
          </section>
        ))}
      </div>
    </NavShell>
  );
}

function RuleCard({ rule, data, showFiltered, extent, highlighted, cardRef, onOpen }: {
  rule: EventRule; data: RuleOccurrences; showFiltered: boolean; extent: { min: number; max: number } | null;
  highlighted: boolean; cardRef: (el: HTMLElement | null) => void; onOpen: (occurrenceIndex: number) => void;
}) {
  const hidden = !showFiltered && rule.suppressed_count === rule.occurrence_count;
  const option = useMemo(
    () => (rule.kind === "cas" ? casStripOption : limitChartOption)(rule, data, showFiltered, extent),
    [rule, data, showFiltered, extent],
  );
  const shown = visibleOccurrences(rule, showFiltered).length;
  const unplaced = unplacedLine(rule);
  // The help sentence carries the OM's qualifier for a limit with an outer
  // bound; it is added only where the sentence doesn't already give it.
  const qualifier = rule.level === "normal_range" && rule.outer_note && !(rule.help ?? "").includes(rule.outer_note)
    ? rule.outer_note : null;
  return (
    <article ref={cardRef} data-testid="rule-card" data-rule={rule.rule_id}
      style={{ background: "var(--panel)", borderRadius: 12, padding: "14px 16px 10px", display: "flex", flexDirection: "column", gap: 8,
        outline: highlighted ? "1px solid var(--brand-tint)" : undefined }}>
      <header style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <span style={{ fontSize: 14, fontWeight: 700 }}>{rule.label}</span>
        {rule.kind === "cas" ? (
          <span data-testid="rule-token" style={{ fontSize: 10, fontWeight: 700, letterSpacing: 0.5, color: "var(--text-tertiary)", border: "1px solid var(--border)", borderRadius: 999, padding: "1px 6px" }}>
            CAS alert · {rule.cas_class}
          </span>
        ) : (
          <span data-testid="rule-token" style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <SeverityBadge severity={rule.level === "normal_range" ? "info" : "limit"} size="sm" />
            {rule.level === "normal_range" && <span style={{ fontSize: 11, color: "var(--text-tertiary)" }}>normal range</span>}
          </span>
        )}
        <span data-testid="rule-counts" style={{ fontSize: 12, color: "var(--text-secondary)" }}>{ruleCounts(rule, data.flights_total)}</span>
        {rule.filter && (
          <span style={{ fontSize: 11, color: "var(--text-tertiary)" }}>
            · your filter: {rule.filter.text}{rule.suppressed_count ? ` (${rule.suppressed_count} within it)` : ""}
          </span>
        )}
      </header>
      {hidden ? (
        <div data-testid="rule-all-hidden" style={{ ...QUIET, padding: "6px 0" }}>{allHiddenLine(rule)}</div>
      ) : shown > 0 ? (
        <EChartBase option={option} height={rule.kind === "cas" ? 64 : 170} onPointClick={(d) => Array.isArray(d) && onOpen(d[2])} />
      ) : null}
      {unplaced && <div style={QUIET}>{unplaced}</div>}
      {rule.help && <div data-testid="rule-help" style={{ ...QUIET, lineHeight: 1.45 }}>{rule.help}</div>}
      {qualifier && <div data-testid="rule-qualifier" style={QUIET}>{qualifier}</div>}
    </article>
  );
}
