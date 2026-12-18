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
  expect(cursor.textContent).toContain("Lane A: 14.0 V");
  expect(cursor.textContent).toContain("Lane B: 13.9 V");
  expect(cursor.textContent).toContain("2310.0 rpm");
  rerender(<ChannelTimeline {...props} activeChannels={["lane_b_volts"]} />);
  expect(cursor.textContent).not.toContain("Lane A:");
  expect(cursor.textContent).toContain("Lane B: 13.9 V");
});
