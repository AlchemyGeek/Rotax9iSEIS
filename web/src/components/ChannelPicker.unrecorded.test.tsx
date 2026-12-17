import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { ChannelPicker } from "./ChannelPicker";
import type { ChannelRegistryEntry } from "../types/contract";

// Spec 07 v0.4 §5: a preset channel the log doesn't record gets no chip.

const entry = (id: string, label: string): ChannelRegistryEntry => ({
  id, label, group: "fuel", unit: null, description: "", slot_group: null, companions: [], unit_variant_of: null,
});
const REGISTRY = [
  entry("fuel_press_psi", "Fuel Press"), entry("fuel_flow_gph", "Fuel Flow"),
  entry("fuel_qty_l_gal", "Fuel Qty L"), entry("fuel_qty_r_gal", "Fuel Qty R"),
  entry("fuel_remaining_gal", "Fuel Rem (est.)"),
];
const ACTIVE = REGISTRY.map((e) => e.id);

function row(available: string[] | null, expand: Set<string> | null) {
  render(
    <ChannelPicker registry={REGISTRY} slotGroups={[]} maxSlots={6} activeSlots={ACTIVE}
      availableChannels={available} colorFor={() => "#fff"} onToggle={() => {}} expandGroups={expand} />,
  );
}

describe("ChannelPicker — unrecorded channels", () => {
  it("no tank senders: no Fuel Qty chips, fuel remaining shown", () => {
    row(["fuel_press_psi", "fuel_flow_gph", "fuel_remaining_gal"], new Set(["fuel"]));
    expect(screen.queryByText(/Fuel\ Qty\ L/)).toBeNull();
    expect(screen.queryByText(/Fuel\ Qty\ R/)).toBeNull();
    expect(screen.getByText(/Fuel\ Rem\ \(est\.\)/)).toBeTruthy();
    expect(screen.getByText(/Fuel\ Press/)).toBeTruthy();
  });

  it("tank senders recorded: both shown", () => {
    row(["fuel_press_psi", "fuel_flow_gph", "fuel_qty_l_gal", "fuel_qty_r_gal"], null);
    expect(screen.getByText(/Fuel\ Qty\ L/)).toBeTruthy();
    expect(screen.queryByText(/Fuel\ Rem\ \(est\.\)/)).toBeNull();
  });

  it("availability unknown: nothing hidden", () => {
    row(null, null);
    expect(screen.getByText(/Fuel\ Qty\ L/)).toBeTruthy();
  });
});

describe("ChannelPicker — popover state", () => {
  it("an active channel the log doesn't record is not ticked", async () => {
    const { fireEvent } = await import("@testing-library/react");
    render(
      <ChannelPicker registry={REGISTRY} slotGroups={[]} maxSlots={6} activeSlots={ACTIVE}
        availableChannels={["fuel_press_psi"]} colorFor={() => "#fff"} onToggle={() => {}} expandGroups={null} />,
    );
    fireEvent.click(screen.getByText(/Add channel/));
    const ticks = screen.queryAllByText("✓");
    expect(ticks.length).toBe(1);
  });
});
