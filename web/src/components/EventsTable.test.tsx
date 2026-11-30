import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import eventsFlight from "../fixtures/flight-events-analysis.json";
import eventsInsights from "../fixtures/flight-events-insights.json";
import casFlight from "../fixtures/flight-cas-analysis.json";
import casInsights from "../fixtures/flight-cas-insights.json";
import { buildEventRows, EVENT_GLYPH } from "../lib/flightEvents";
import type { CasEvent, FlightAnalysis, InsightSet } from "../types/contract";

vi.mock("../lib/engineClient", () => ({ getEngineClient: () => ({}) }));

import { EventsTable, eventRuleId, type EventsTableProps } from "./EventsTable";

// Spec 03 v0.16 §5.2 / Spec 09 v0.19 §12.1 — the Events section. The
// "real-shaped" fixture (web/scripts/gen_cas_fixture.py, synthetic): four
// fuel-pressure events (three inside a +1.5 psi filter, one beyond it),
// one oil-temperature event, one ENGINE ECU GROUND run in TAXI.

const efa = eventsFlight as unknown as FlightAnalysis;
const eis = eventsInsights as unknown as InsightSet;

function table(fa: FlightAnalysis, iset: InsightSet, extra: Partial<EventsTableProps> = {}) {
  const rows = buildEventRows(fa, iset);
  const props: EventsTableProps = {
    rows, flightId: fa.flight_id, activeEventId: null, interactive: true, annotations: [],
    filterSummaryById: { flt_fuel_press: "up to +1.5 psi" },
    ecuRuns: fa.ecu_runs, casEvents: fa.exceedances.filter((e): e is CasEvent => (e as CasEvent).source === "cas"),
    onOpen: vi.fn(), onSaveNote: vi.fn(), onDeleteNote: vi.fn(), onFilterSaved: vi.fn(), ...extra,
  };
  render(<EventsTable {...props} />);
  return { rows, props };
}

describe("Events table", () => {
  it("is one chronological list of both sources, numbered like the chart markers", () => {
    const rows = buildEventRows(efa, eis);
    expect(rows.map((r) => r.source)).toEqual(["cas", "limit", "limit", "limit", "limit", "limit"]);
    expect(rows.map((r) => r.n)).toEqual([1, 2, 3, 4, 5, 6]);
    const times = rows.map((r) => r.elapsed_s ?? 0);
    expect([...times].sort((a, b) => a - b)).toEqual(times);
    expect(EVENT_GLYPH).toEqual({ limit: "▲", cas: "◆" });
  });

  it("collapses filtered events to one line per target, expandable; the breach is a normal row marked beyond your filter", () => {
    table(efa, eis);
    const group = screen.getByTestId("filtered-group");
    expect(group.textContent).toContain("3 Fuel pressure maximum events within your filter: up to +1.5 psi");
    // Visible rows: the ENGINE ECU event, the fuel-pressure breach, the oil-temperature event.
    let visible = screen.getAllByTestId("event-row");
    expect(visible.map((r) => r.firstElementChild?.textContent)).toEqual(["◆1", "▲5", "▲6"]);
    const breach = visible[1];
    expect(within(breach).getByText("beyond your filter")).toBeTruthy();
    expect(within(breach).getByText("+3.5 psi")).toBeTruthy();
    fireEvent.click(within(group).getByRole("button"));
    visible = screen.getAllByTestId("event-row");
    expect(visible.map((r) => r.firstElementChild?.textContent)).toEqual(["◆1", "▲2", "▲3", "▲4", "▲5", "▲6"]);
  });

  it("gives limit and CAS rows the same actions, with the right filter wording", () => {
    table(efa, eis);
    const [cas, breach, oil] = screen.getAllByTestId("event-row");
    expect(within(cas).getByText("Filter this alert…")).toBeTruthy();
    expect(within(breach).getByText("Edit filter…")).toBeTruthy();
    expect(within(oil).getByText("Filter this limit…")).toBeTruthy();
    for (const row of [cas, breach, oil]) {
      expect(within(row).getByText("Chart")).toBeTruthy();
      expect(within(row).getByText("Add a note")).toBeTruthy();
    }
    expect(within(cas).getByText("Filter this alert…").getAttribute("title")).toBe("All flights in this workspace — this alert");
    expect(within(oil).getByText("Filter this limit…").getAttribute("title")).toBe("All flights in this workspace — this limit");
    expect(within(cas).getByText(/below the lane-check band \(4,000 ± 500\)/)).toBeTruthy();
  });

  it("opens a row on the chart, and expands a CAS row to its context and the flight's runs by class", () => {
    const { props } = table(casFlight as unknown as FlightAnalysis, casInsights as unknown as InsightSet);
    const [ground, inflight] = screen.getAllByTestId("event-row");
    expect(inflight.textContent).toContain("CRUISE");
    fireEvent.click(within(ground).getByText("Chart"));
    expect(props.onOpen).toHaveBeenCalledWith(expect.objectContaining({ source: "cas", n: 1 }));
    fireEvent.click(ground);
    expect(screen.getByText(/on the ground, engine running \(1\)/)).toBeTruthy();
    expect(screen.getByText(/in flight \(1\)/)).toBeTruthy();
  });

  it("a phase-suppressed row says so, with its phases (Spec 09 v0.20)", () => {
    const iset = JSON.parse(JSON.stringify(eis)) as InsightSet;
    const filtered = iset.topics.find((t) => t.topic_id === "limit_exceedances")!.insights.find((i) => i.filter?.outcome === "suppressed")!;
    filtered.events = filtered.events!.map((e) => ({ ...e, suppressed_by: "phase", phases: ["CRUISE"] })) as typeof filtered.events;
    table(efa, iset);
    fireEvent.click(within(screen.getByTestId("filtered-group")).getByRole("button"));
    const rows = screen.getAllByTestId("event-row").filter((r) => r.textContent?.includes("suppressed (phase: CRUISE)"));
    expect(rows).toHaveLength(3);
  });

  it("has one line when the flight has no events", () => {
    table({ ...efa, exceedances: [] }, eis);
    expect(screen.getByText("No events on this flight")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("scrolls horizontally rather than wrapping", () => {
    table(efa, eis);
    expect(screen.getByTestId("events-scroll").style.overflowX).toBe("auto");
    expect(screen.getAllByTestId("event-row")[0].querySelector("td")!.style.whiteSpace).toBe("nowrap");
  });

  it("reads a normal_range event's own sentence and ends a limit row with the limit's help (Spec 09 v0.22 §12.1)", () => {
    const fa = structuredClone(efa);
    const fuel = fa.exceedances.filter((e) => (e as { limit_id?: string }).limit_id === "fuel_press_max");
    const band = fuel[fuel.length - 1] as unknown as Record<string, unknown>;
    Object.assign(band, {
      level: "normal_range", outer_value: 51, outer_note: "OM: acceptable for max. 3 s after a power setting change",
      text: "Fuel pressure 49.5 psi for 40 s — above the 46 psi normal maximum, below 51 psi. OM: acceptable for max. 3 s after a power setting change.",
    });
    fa.limits = (fa.limits ?? []).map((l) => (l.id === "fuel_press_max"
      ? { ...l, outer_value: 51, help: "OM normal maximum: 46 psi; outer figure 51 psi." } : l));
    table(fa, eis);
    const row = screen.getAllByTestId("event-row").find((r) => r.textContent?.includes("Fuel pressure maximum"))!;
    expect(row.textContent).toContain("outer 51 psi");
    fireEvent.click(row);
    const text = screen.getByTestId("event-level-text").textContent ?? "";
    expect(text).toContain("above the 46 psi normal maximum, below 51 psi");
    expect(text).not.toMatch(/exceed|against the OM/i);
    expect(screen.getAllByTestId("event-limit-help")[0].textContent).toBe("OM normal maximum: 46 psi; outer figure 51 psi.");
  });

  it("offers All occurrences → on every row, naming the row's rule (Spec 09 v0.24 §12.1)", () => {
    const onAllOccurrences = vi.fn();
    const { rows } = table(efa, eis, { onAllOccurrences });
    expect(rows.map(eventRuleId)).toEqual(["cas:ENGINE ECU", ...rows.slice(1).map((r) => {
      const e = r.event as { limit_id: string; level?: string };
      return `${e.limit_id}/${e.level ?? "limit"}`;
    })]);
    const visible = screen.getAllByTestId("event-row");
    expect(visible.every((r) => within(r).queryByTestId("all-occurrences"))).toBe(true);
    fireEvent.click(within(visible[0]).getByTestId("all-occurrences"));
    expect(onAllOccurrences).toHaveBeenCalledWith("cas:ENGINE ECU");
    fireEvent.click(within(visible[1]).getByTestId("all-occurrences"));
    expect(onAllOccurrences).toHaveBeenLastCalledWith(eventRuleId(rows[4]));
  });
});
