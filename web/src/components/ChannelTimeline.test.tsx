import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ChannelTimeline } from "./ChannelTimeline";

vi.mock("./EChartBase", () => ({
  EChartBase: ({ option }: { option: { tooltip: { formatter: (point: { axisValue: number }) => string } } }) =>
    <div data-testid="cursor">{option.tooltip.formatter({ axisValue: 33 })}</div>,
}));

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
  const cursor = screen.getByTestId("cursor");
  expect(cursor.textContent).toContain("14.0 V  Lane A");
  expect(cursor.textContent).toContain("13.9 V  Lane B");
  expect(cursor.textContent).toContain("2310.0 rpm");
  rerender(<ChannelTimeline {...props} activeChannels={["lane_b_volts"]} />);
  expect(cursor.textContent).not.toContain("Lane A");
  expect(cursor.textContent).toContain("13.9 V  Lane B");
});

it("shows each cylinder after its own EGT value and unit in any chart order", () => {
  const cylinders = [4, 2, 1, 3];
  const channels = Object.fromEntries(cylinders.map(n => [
    "egt" + n + "_f", { label: "EGT " + n, unit: "°F", points: [[33, 1200 + n]] },
  ]));
  render(<ChannelTimeline phases={[]} colorFor={() => "#aaa"} series={{ flight_id: "fixture", channels }}
    activeChannels={Object.keys(channels)} />);
  for (const n of cylinders) {
    expect(screen.getByTestId("cursor").textContent).toContain((1200 + n) + ".0 °F  EGT " + n);
  }
});
