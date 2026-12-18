import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { SkyViewConfiguration } from "./SkyViewConfiguration";

const request = vi.hoisted(() => vi.fn());
vi.mock("../../lib/engineClient", () => ({ getEngineClient: () => ({ aircraftConfig: request }) }));

it("hides configuration in a Garmin-only workspace", async () => {
  request.mockResolvedValue({ groups: [] });
  const { container } = render(<SkyViewConfiguration />);
  await waitFor(() => expect(request).toHaveBeenCalled());
  expect(container.textContent).toBe("");
});

it("freezes a selected range and keeps it inside one aircraft group", async () => {
  const group = {
    aircraft_idents: ["Sample"],
    configurations: [{ config_id: "cfg", problems: [], assignments: [] }],
    observations: [], assignments: [],
    recordings: ["f1", "f2", "f3", "f4"].map(flight_id => ({
      flight_id, date: "2026-01-02T00:00:00", recorded: true, pressure: { requires_manifold: true },
    })),
  };
  request.mockResolvedValue({ groups: [group, { ...group, aircraft_idents: ["Other"] }] });
  render(<SkyViewConfiguration />);
  const boxes = await screen.findAllByRole("checkbox");
  fireEvent.click(boxes[0]); fireEvent.click(boxes[2]);
  fireEvent.click(screen.getByText("Select between two"));
  fireEvent.change(screen.getByLabelText("Configuration to assign"), { target: { value: "cfg" } });
  fireEvent.click(screen.getByText("Assign selected (3)"));
  await screen.findByRole("status");
  expect(request).toHaveBeenLastCalledWith({ action: "assign", aircraft_idents: ["Sample"],
    config_id: "cfg", flight_ids: ["f1", "f2", "f3"] }, undefined);
  fireEvent.submit(screen.getByText("Add configuration…").closest("form")!);
  expect((await screen.findByRole("alert")).textContent).toContain("Select one DFG and one SFG");
});
