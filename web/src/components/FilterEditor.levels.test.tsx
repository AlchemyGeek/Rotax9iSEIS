import { fireEvent, render, screen } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import limitProposal from "../fixtures/limit-filter-proposal.json";
import type { FilterPreview, FilterTarget } from "../types/contract";

// Spec 09 v0.22 §12.1 — a limit with an outer bound: the editor states
// both figures and that one filter covers both levels; the preview counts
// what it hides and leaves visible at each level.

const preview: FilterPreview = {
  target: { kind: "limit", limit_id: "fuel_press_max" }, valid: true, diagnostics: [], flights_considered: 8,
  events_total: 6, events_hidden: 4, flights_affected: 3, flights_with_breach: 1, flights: [],
  levels: { suppressed: { normal_range: 4, limit: 0 }, visible: { normal_range: 1, limit: 1 } },
};

vi.mock("../lib/engineClient", () => ({
  getEngineClient: () => ({
    proposeFilter: async () => ({
      ...limitProposal,
      limit: {
        ...limitProposal.limit, id: "fuel_press_max", label: "Fuel pressure maximum", unit: "psi",
        limit_type: "MAX", limit_value: 46, outer_value: 51,
        outer_note: "OM: acceptable for max. 3 s after a power setting change",
      },
    }),
    previewFilter: async () => preview,
  }),
}));

import { FilterEditor } from "./FilterEditor";

const LIMIT: FilterTarget = { kind: "limit", limit_id: "fuel_press_max" };

describe("FilterEditor with an outer bound", () => {
  it("states both figures and previews by level", async () => {
    render(<FilterEditor target={LIMIT} onSaved={() => {}} onCancel={() => {}} />);
    const note = await screen.findByTestId("filter-levels-note");
    expect(note.parentElement?.textContent).toContain("OM normal max 46 psi · outer 51 psi");
    expect(note.textContent).toContain("OM: acceptable for max. 3 s after a power setting change.");
    expect(note.textContent).toContain("the filter applies to them and to readings beyond 51 psi");
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    const p = await screen.findByTestId("level-preview");
    expect(p.textContent).toBe(
      "Hidden: 4 between the OM figures, 0 beyond 51 psi. Still visible: 1 between the OM figures, 1 beyond 51 psi.");
  });
});
