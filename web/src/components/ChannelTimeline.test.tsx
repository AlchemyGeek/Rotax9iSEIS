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

it("uses precise ticks on a 21-second selection and rolls cursor seconds into minutes", () => {
  render(<ChannelTimeline phases={[]} colorFor={() => "#aaa"} zoomWindow={[10, 31]}
    series={{ flight_id: "fixture", channels: { rpm: { label: "RPM", unit: "rpm", points: [[0, 1], [60, 2]] } } }}
    activeChannels={["rpm"]} />);
  expect(screen.getByTestId("ticks").textContent).toBe("00:10 00:15 00:20 00:25 00:30");
  expect(screen.getByTestId("ticks").dataset.hide).toBe("true");
  expect(screen.getByTestId("carry").textContent).toContain("01:00 elapsed");
});
