import { describe, it, expect } from "vitest";
import { flightPlace } from "./FlightView";

describe("flightPlace — the Flight view header's place", () => {
  it("uses the route found from the track (any source)", () => {
    expect(flightPlace({ route: ["KAAA", "KBBB"] }, null)).toBe("KAAA → KBBB");
  });
  it("a local flight shows its airport once", () => {
    expect(flightPlace({ route: ["KAAA", "KAAA"] }, null)).toBe("KAAA");
  });
  it("a ground session with only a departure airport", () => {
    expect(flightPlace({ route: [], dep_airport: "KAAA" }, null)).toBe("KAAA");
  });
  it("falls back to the file name's airport, then a dash", () => {
    expect(flightPlace(null, "KTOA")).toBe("KTOA");
    expect(flightPlace({ route: ["?"] }, null)).toBe("—");
  });
});
