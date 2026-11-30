import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { EChartsOption } from "echarts";
import type { EventRule, RuleOccurrence, RuleOccurrences, WorkspaceSettings } from "../types/contract";
import { occurrenceTooltip, phasesText } from "../lib/eventsPage";
import { colors } from "../theme/colors";

// Spec 09 v0.24 §12.5 (Phase 10) — the Events page on synthetic data: groups
// in the engine's order with their counts, both OM figures drawn, suppressed
// occurrences hollow, *Show filtered* (remembered per workspace, order kept,
// a fully suppressed rule's line), the empty state, click-through, and no
// "exceed" on a normal_range card (acceptance 40–44, 46).

const charts: { rule: string; option: EChartsOption; onPointClick?: (d: unknown) => void }[] = [];
vi.mock("../components/EChartBase", () => ({
  EChartBase: (props: { option: EChartsOption; onPointClick?: (d: unknown) => void }) => {
    charts.push({ rule: "", option: props.option, onPointClick: props.onPointClick });
    return <div data-testid="chart-stub" />;
  },
}));

function occ(flight: string, tach: number, peak: number | null, extra: Partial<RuleOccurrence> = {}): RuleOccurrence {
  return {
    flight_id: flight, event_id: `${flight}@${tach}`, start_s: 100, end_s: 160, start_utc: `2026-01-0${Math.round(tach) % 9 + 1}T12:00:00`,
    local_start: "2026-01-01 04:00:00 PST", tach_h: tach, duration_s: 60, phases: ["CRUISE"], suppressed: false,
    suppressed_by: null, peak, excess: null, ...extra,
  };
}

function rule(r: Partial<EventRule> & Pick<EventRule, "rule_id" | "group" | "occurrences">): EventRule {
  const occurrences = r.occurrences;
  return {
    kind: "limit", target: r.rule_id.split("/")[0], label: r.rule_id, level: "limit", unit: "psi", limit_type: "MAX",
    normal_value: 46, outer_value: null, outer_note: null, help: "OM maximum.", filter: null,
    occurrence_count: occurrences.length, flight_count: new Set(occurrences.map((o) => o.flight_id)).size,
    suppressed_count: occurrences.filter((o) => o.suppressed).length, unplaced_count: 0,
    last_start_utc: null, last_date: "2026-01-09", ...r,
  } as EventRule;
}

const FUEL_HELP = "OM normal maximum: 46 psi; outer figure 51 psi. OM: acceptable for max. 3 s after a power setting change. "
  + "A reading between the two is reported at info, with both figures.";

function sample(): RuleOccurrences {
  return {
    flights_total: 5,
    flights: { a: { date: "2026-01-01", route: "KAAA–KBBB", name: null, airport: "KAAA" }, b: { date: "2026-01-02", route: null, name: "Hop", airport: null } },
    rules: [
      rule({ rule_id: "overboost/limit", group: "WARNING", label: "Overboost", unit: "s", normal_value: 300,
        occurrences: [occ("a", 10, 320), occ("b", 12, 310)] }),
      rule({ rule_id: "cas:ENGINE ECU", kind: "cas", target: "cas:ENGINE ECU", cas_id: "ENGINE ECU", cas_class: "WARNING",
        group: "WARNING", label: "ENGINE ECU", level: null, normal_value: null, help: null,
        occurrences: [occ("b", 11, null, { classification: "GROUND", phases: ["TAXI"], not_lane_check_reason: "rpm_below_band" })] }),
      rule({ rule_id: "rpm_idle_min/limit", group: "CAUTION", label: "Idle RPM minimum", unit: "rpm", limit_type: "MIN", normal_value: 1800,
        filter: { filter_id: "f1", band_edge: 1700, text: "up to -100 rpm" },
        occurrences: [occ("a", 10, 1750, { suppressed: true, suppressed_by: "magnitude" }), occ("b", 12, 1720, { suppressed: true, suppressed_by: "magnitude" })] }),
      rule({ rule_id: "fuel_press_max/normal_range", group: "info", label: "Fuel pressure maximum", level: "normal_range",
        normal_value: 46, outer_value: 51, outer_note: "OM: acceptable for max. 3 s after a power setting change", help: FUEL_HELP,
        occurrences: [occ("a", 10, 47.1), occ("a", 10.5, 50.4), occ("b", 12, 48)] }),
    ],
  };
}

let data: RuleOccurrences = sample();
let settings: WorkspaceSettings = { active_engine_profile: "916iS" };
const saved: WorkspaceSettings[] = [];
vi.mock("../lib/engineClient", async () => {
  const actual = await vi.importActual<typeof import("../lib/engineClient")>("../lib/engineClient");
  const overrides: Record<string, unknown> = {
    listRuleOccurrences: async () => data,
    getWorkspaceSettings: async () => settings,
    saveWorkspaceSettings: async (s: WorkspaceSettings) => { saved.push(s); settings = s; return s; },
    getCapabilities: async () => ({ host: "server", engine_version: "1.2.0", host_version: "1.2.0", features: {} }),
    filterHealth: async () => ({ health: [], attention_count: 0 }),
    listWorkspaces: async () => [],
    getActiveWorkspace: async () => ({ active: true }),
  };
  const client = new Proxy(overrides, {
    get: (target, prop: string) => target[prop] ?? (async () => { throw new Error(`unmocked ${prop}`); }),
  });
  return { ...actual, getEngineClient: () => client };
});

import { Events } from "./Events";

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname}{loc.search}</div>;
}

async function renderPage(path = "/events") {
  charts.length = 0;
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/events" element={<Events />} />
        <Route path="/flights/:id" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
  await screen.findAllByTestId("rule-card");
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
function seriesOf(option: EChartsOption): any[] {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  return option.series as any[];
}

function lastChartFor(ruleIndex: number) {
  // Charts render in card order; the last len(rules) pushes are the current render.
  const n = screen.getAllByTestId("chart-stub").length;
  return charts.slice(-n)[ruleIndex];
}

beforeEach(() => {
  data = sample();
  settings = { active_engine_profile: "916iS" };
  saved.length = 0;
});

describe("Events page (Spec 09 v0.24 §12.5)", () => {
  it("groups the engine's order by severity, each with its count of rules, and words the counts", async () => {
    await renderPage();
    const groups = screen.getAllByTestId("events-group");
    expect(groups.map((g) => g.getAttribute("data-group"))).toEqual(["WARNING", "CAUTION", "info"]);
    expect(groups.map((g) => within(g).getByRole("heading").textContent)).toEqual(
      ["WARNING · 2 rules", "CAUTION · 1 rule", "info · 1 rule"]);
    expect(screen.getAllByTestId("rule-card").map((c) => c.getAttribute("data-rule"))).toEqual(
      ["overboost/limit", "cas:ENGINE ECU", "rpm_idle_min/limit", "fuel_press_max/normal_range"]);
    const fuel = screen.getAllByTestId("rule-card")[3];
    expect(within(fuel).getByTestId("rule-counts").textContent).toBe("3 occurrences on 2 of 5 flights · last 2026-01-09");
    // A CAS alert's card carries its class; no level token.
    expect(within(screen.getAllByTestId("rule-card")[1]).getByTestId("rule-token").textContent).toBe("CAS alert · WARNING");
  });

  it("draws both OM figures on a limit with an outer bound, one on a limit without (acceptance 40)", async () => {
    await renderPage();
    const lineValues = (i: number) => seriesOf(lastChartFor(i).option).filter((s) => s.markLine)
      .map((s) => [s.markLine.data[0].name, s.markLine.data[0].yAxis, s.markLine.label.formatter]);
    // Card order without the CAS strip's chart: overboost 0, ECU 1, idle 2, fuel 3.
    expect(lineValues(3)).toEqual([["normal", 46, "OM normal max 46 psi"], ["outer", 51, "OM outer figure 51 psi"]]);
    expect(lineValues(0)).toEqual([["normal", 300, "OM max 300 s"]]);
    // The CAS strip has no value axis and no line.
    expect(lineValues(1)).toEqual([]);
    // The 50.4 psi occurrence lies between the two lines (acceptance 39's shape).
    const fuelPoints = seriesOf(lastChartFor(3).option)[0].data as number[][];
    expect(fuelPoints.map((d) => d[1])).toContain(50.4);
  });

  it("draws suppressed occurrences hollow with the band edge; Show filtered off hides them, keeps the order and says so", async () => {
    await renderPage();
    const idle = seriesOf(lastChartFor(2).option);
    expect(idle[0].data).toEqual([]);                     // nothing solid
    expect(idle[1].data.length).toBe(2);                  // two hollow
    expect(idle[1].itemStyle.color).toBe(colors.panel);   // a ring: filled with the card, bordered in the point colour
    expect(idle[1].itemStyle.borderColor).toBe(idle[0].itemStyle.color);
    expect(idle.filter((s) => s.markLine).map((s) => s.markLine.data[0].yAxis)).toEqual([1800, 1700]);

    const order = screen.getAllByTestId("rule-card").map((c) => c.getAttribute("data-rule"));
    await act(async () => { fireEvent.click(within(screen.getByTestId("show-filtered")).getByRole("checkbox")); });
    expect(screen.getAllByTestId("rule-card").map((c) => c.getAttribute("data-rule"))).toEqual(order);
    expect(screen.getByTestId("rule-all-hidden").textContent).toBe("all 2 occurrences are hidden by your filter");
    // No chart for the hidden card; the others drop their band edge (none here) and hollow points.
    expect(screen.getAllByTestId("chart-stub").length).toBe(3);
    expect(saved.at(-1)?.events_show_filtered).toBe(false);
  });

  it("remembers Show filtered off for the workspace", async () => {
    settings = { active_engine_profile: "916iS", events_show_filtered: false };
    await renderPage();
    expect(await screen.findByTestId("rule-all-hidden")).toBeTruthy();
    expect((within(screen.getByTestId("show-filtered")).getByRole("checkbox") as HTMLInputElement).checked).toBe(false);
  });

  it("opens the flight at the occurrence when a point or tick is selected (acceptance 44)", async () => {
    await renderPage();
    const fuel = lastChartFor(3);
    // Every shown mark has a tap target: the invisible, larger series.
    const targets = seriesOf(fuel.option)[2];
    expect(targets.data.length).toBe(3);
    expect(targets.symbolSize).toBeGreaterThanOrEqual(24);
    await act(async () => { fuel.onPointClick!(targets.data[1]); });
    expect(screen.getByTestId("where").textContent).toBe(`/flights/a?event=${encodeURIComponent("a@10.5")}`);
  });

  it("opens a CAS tick's flight too, and its tooltip names the class and the reason", async () => {
    await renderPage();
    const ecu = lastChartFor(1);
    const tooltip = occurrenceTooltip(data.rules[1], data.rules[1].occurrences[0], data);
    expect(tooltip[1]).toBe("on the ground, engine running (TAXI), 1 min — below the lane-check band");
    await act(async () => { ecu.onPointClick!(seriesOf(ecu.option)[2].data[0]); });
    expect(screen.getByTestId("where").textContent).toBe(`/flights/b?event=${encodeURIComponent("b@11")}`);
  });

  it("names a long occurrence's phases once each", () => {
    expect(phasesText(["TAXI", "TAKEOFF_ROLL", "CLIMB"])).toBe("TAXI → TAKEOFF_ROLL → CLIMB");
    expect(phasesText(["DESCENT", "CLIMB", "DESCENT", "CLIMB", "CRUISE"])).toBe("DESCENT, CLIMB, CRUISE");
  });

  it("never says exceed on a normal_range card or its points (acceptance 46)", async () => {
    await renderPage();
    const fuel = screen.getAllByTestId("rule-card")[3];
    expect(fuel.textContent).not.toMatch(/exceed/i);
    const r = data.rules[3];
    for (const o of r.occurrences) expect(occurrenceTooltip(r, o, data).join(" ")).not.toMatch(/exceed/i);
    const labels = seriesOf(lastChartFor(3).option).filter((s) => s.markLine).map((s) => s.markLine.label.formatter);
    expect(labels.join(" ")).not.toMatch(/exceed/i);
  });

  it("opens at a rule's card from ?rule=", async () => {
    await renderPage("/events?rule=rpm_idle_min");
    const card = screen.getAllByTestId("rule-card").find((c) => c.getAttribute("data-rule") === "rpm_idle_min/limit")!;
    expect(card.style.outline).toContain("1px solid");
  });

  it("with no events says so in one sentence (acceptance 42)", async () => {
    data = { flights_total: 7, rules: [], flights: {} };
    charts.length = 0;
    render(<MemoryRouter initialEntries={["/events"]}><Events /></MemoryRouter>);
    expect((await screen.findByTestId("events-empty")).textContent).toBe("No limit or CAS events on the 7 flights in this workspace.");
    expect(screen.queryAllByTestId("rule-card")).toEqual([]);
  });
});
