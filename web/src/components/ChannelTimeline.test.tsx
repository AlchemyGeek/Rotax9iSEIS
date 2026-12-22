import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ChannelTimeline } from "./ChannelTimeline";

vi.mock("./EChartBase", () => ({
  EChartBase: ({ option }: { option: {
    xAxis: { axisLabel: { formatter: (v: number) => string; hideOverlap: boolean } };
    tooltip: { formatter: (point: { axisValue: number }) => string } } }) =>
    <>
      <div data-testid="cursor">{option.tooltip.formatter({ axisValue: 33 })}</div>
      <div data-testid="carry">{option.tooltip.formatter({ axisValue: 59.8 })}</div>
      <div data-testid="ticks" data-hide={option.xAxis.axisLabel.hideOverlap}>
        {[10, 15, 20, 25, 30].map(option.xAxis.axisLabel.formatter).join(" ")}
      </div>
    </>,
}));

// The mock prints the tooltip HTML as text; parse it into its rows.
function cursorRows(testId = "cursor") {
  const doc = new DOMParser().parseFromString(screen.getByTestId(testId).textContent ?? "", "text/html");
  return [...doc.querySelectorAll("[data-cursor-row]")].map((row) => {
    const [value, label] = [...row.querySelectorAll("span")].map((s) => s.textContent);
    return { value, label, color: (row as HTMLElement).style.color };
  });
}

it("identifies lane voltages by channel even when reversed or shown alone", () => {
  const props = {
    phases: [], colorFor: () => "#aaa",
    series: { flight_id: "fixture", channels: {
      lane_a_volts: { label: "Lane A Volts", unit: "V", points: [[33, 14]] },
      lane_b_volts: { label: "Lane B Volts", unit: "V", points: [[33, 13.9]] },
      rpm: { label: "RPM", unit: "rpm", points: [[33, 2310]] },
    } },
  };
  const { rerender } = render(<ChannelTimeline {...props} activeChannels={["rpm", "lane_b_volts", "lane_a_volts"]} />);
  expect(cursorRows().map((r) => [r.value, r.label])).toEqual([
    ["2310.0 rpm", "RPM"], ["13.9 V", "Lane B"], ["14.0 V", "Lane A"],
  ]);
  rerender(<ChannelTimeline {...props} activeChannels={["lane_b_volts"]} />);
  expect(cursorRows().map((r) => [r.value, r.label])).toEqual([["13.9 V", "Lane B"]]);
});

it("shows each cylinder after its own EGT value and unit in any chart order", () => {
  const cylinders = [4, 2, 1, 3];
  const channels = Object.fromEntries(cylinders.map(n => [
    "egt" + n + "_f", { label: "EGT " + n, unit: "°F", points: [[33, 1200 + n]] },
  ]));
  render(<ChannelTimeline phases={[]} colorFor={() => "#aaa"} series={{ flight_id: "fixture", channels }}
    activeChannels={Object.keys(channels)} />);
  expect(cursorRows().map((r) => [r.value, r.label])).toEqual(cylinders.map((n) => [(1200 + n) + ".0 °F", "EGT " + n]));
});

it("labels every thermal channel from its metadata, even when traces share a colour and unit", () => {
  const channels = {
    oil_temp_f: { label: "Oil Temp", unit: "°F", points: [[33, 187]] },
    coolant_temp_f: { label: "Coolant Temp", unit: "°F", points: [[33, 157]] },
    oat_c: { label: "OAT", unit: "°C", points: [[33, 19]] },
    vs_fpm: { label: "Vertical Speed", unit: "ft/min", points: [[33, 121]] },
  };
  render(<ChannelTimeline phases={[]} colorFor={() => "#123456"} series={{ flight_id: "fixture", channels }}
    activeChannels={["vs_fpm", "oat_c", "coolant_temp_f", "oil_temp_f"]} />);
  const rows = cursorRows();
  expect(rows.map((r) => [r.value, r.label])).toEqual([
    ["121.0 ft/min", "Vertical Speed"], ["19.0 °C", "OAT"], ["157.0 °F", "Coolant Temp"], ["187.0 °F", "Oil Temp"],
  ]);
  expect(new Set(rows.map((r) => r.color)).size).toBe(1);
});

it("labels EGT Spread beside the cylinders and keeps each trace colour", () => {
  const colorOf: Record<string, string> = { egt1_f: "#111111", egt_spread_f: "#222222" };
  const channels = {
    egt1_f: { label: "EGT 1", unit: "°F", points: [[33, 1565]] },
    egt_spread_f: { label: "EGT Spread", unit: "°F", points: [[33, 81]] },
  };
  render(<ChannelTimeline phases={[]} colorFor={(id) => colorOf[id]} series={{ flight_id: "fixture", channels }}
    activeChannels={["egt1_f", "egt_spread_f"]} />);
  expect(cursorRows()).toEqual([
    { value: "1565.0 °F", label: "EGT 1", color: "rgb(17, 17, 17)" },
    { value: "81.0 °F", label: "EGT Spread", color: "rgb(34, 34, 34)" },
  ]);
});

it("escapes custom labels and units, falls back to the id, and invents no value for a gap", () => {
  const channels = {
    analog_7: { label: "<img src=x onerror=alert(1)> Fuel press & aux", unit: "<b>psi</b>", points: [[33, 4.25]] },
    custom_x: { label: "  ", unit: "u", points: [[33, 1]] },
    fuel_flow_gph: { label: "Fuel Flow", unit: "gph", points: [[33, null]] },
  };
  render(<ChannelTimeline phases={[]} colorFor={() => "#aaa"} series={{ flight_id: "fixture", channels }}
    activeChannels={Object.keys(channels)} />);
  const html = screen.getByTestId("cursor").textContent ?? "";
  expect(html).not.toContain("<img");
  expect(html).not.toContain("<b>");
  expect(cursorRows().map((r) => [r.value, r.label])).toEqual([
    ["4.3 <b>psi</b>", "<img src=x onerror=alert(1)> Fuel press & aux"], ["1.0 u", "custom_x"],
  ]);
});

it("uses precise ticks on a 21-second selection and rolls cursor seconds into minutes", () => {
  render(<ChannelTimeline phases={[]} colorFor={() => "#aaa"} zoomWindow={[10, 31]}
    series={{ flight_id: "fixture", channels: { rpm: { label: "RPM", unit: "rpm", points: [[0, 1], [60, 2]] } } }}
    activeChannels={["rpm"]} />);
  expect(screen.getByTestId("ticks").textContent).toBe("00:10 00:15 00:20 00:25 00:30");
  expect(screen.getByTestId("ticks").dataset.hide).toBe("true");
  expect(screen.getByTestId("carry").textContent).toContain("01:00 elapsed");
});

it("wraps a long label inside the nowrap tooltip while the value stays on one line", () => {
  const channels = { analog_3: { label: "Auxiliary manifold pressure sensor", unit: "inHg", points: [[33, 27.5]] } };
  render(<ChannelTimeline phases={[]} colorFor={() => "#aaa"} series={{ flight_id: "fixture", channels }}
    activeChannels={["analog_3"]} />);
  const doc = new DOMParser().parseFromString(screen.getByTestId("cursor").textContent ?? "", "text/html");
  const [value, label] = [...doc.querySelectorAll("[data-cursor-row] span")] as HTMLElement[];
  expect(value.style.whiteSpace).toBe("nowrap");
  expect(label.style.whiteSpace).toBe("normal");
  expect(label.style.minWidth).toBe("0px");
  expect(label.style.overflowWrap).toBe("anywhere");
  expect(label.style.maxWidth).toBe("22ch");
});
