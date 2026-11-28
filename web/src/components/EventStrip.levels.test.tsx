import { render, screen } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import type { EChartsOption } from "echarts";
import { EventStrip } from "./EventStrip";
import type { EventTick, Frequency } from "../types/contract";

// Spec 12 v0.11 §8.4 — a limit with an outer bound (Spec 09 §6.9): the
// strip marks each flight's level and its header states both frequencies,
// never "exceeded" of the band.
let lastOption: EChartsOption | undefined;
vi.mock("./EChartBase", () => ({
  EChartBase: (props: { option: EChartsOption }) => {
    lastOption = props.option;
    return <div data-testid="chart-stub" />;
  },
}));

const outerFreq: Frequency = {
  recent: { events: 1, flights: 2 }, reference: { events: 0, flights: 2 }, delta: 0, z: null, qualifies: false,
  level: "limit",
};
const frequency: Frequency = {
  recent: { events: 2, flights: 2 }, reference: { events: 1, flights: 2 }, delta: 0.5, z: null, qualifies: false,
  level: "normal_range", outer: outerFreq,
};
const events: EventTick[] = [
  { flight_id: "f0", date: "2026-09-01", x: 0, has_event: false, level: null },
  { flight_id: "f1", date: "2026-09-02", x: 1, has_event: true, level: "normal_range" },
  { flight_id: "f2", date: "2026-09-03", x: 2, has_event: true, level: "normal_range" },
  { flight_id: "f3", date: "2026-09-04", x: 3, has_event: true, level: "limit" },
];

describe("EventStrip with an outer bound", () => {
  it("states both frequencies and never says exceeded", () => {
    render(<EventStrip events={events} frequency={frequency} highlightFlight={null} onOpenFlight={() => {}}
      outer={{ value: 51, unit: "psi" }} />);
    const header = screen.getByText(/in the normal range on 2 of 2 recent flights · 1 of 2 earlier; beyond 51 psi on 1 of 2 · 0 of 2/);
    expect(header.textContent).not.toMatch(/exceed/i);
  });

  it("gives a normal_range flight a mid-height tick, a limit-level one the tall tick", () => {
    render(<EventStrip events={events} frequency={frequency} highlightFlight={null} onOpenFlight={() => {}} />);
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const series = (lastOption!.series as any[])[0];
    const heights = series.data.map((d: unknown[]) => series.symbolSize(d)[1]);
    expect(heights).toEqual([7, 11, 11, 16]);
  });
});
