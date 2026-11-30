import { describe, expect, it } from "vitest";
import { formatSeconds, readingFor } from "./FilterHealthCharts";

describe("Filter charts show the reading and the time (Spec 09 v0.25 §12.2)", () => {
  it("turns an excess into the reading on either side of the limit", () => {
    expect(readingFor(1800, "MIN", 20)).toBe(1780);   // idle rpm 20 below its 1800 minimum
    expect(readingFor(5800, "MAX", 20)).toBe(5820);
  });
  it("writes seconds as a duration", () => {
    expect(formatSeconds(31)).toBe("31 s");
    expect(formatSeconds(221)).toBe("3 min 41 s");
    expect(formatSeconds(3900)).toBe("1 h 05 min");
  });
});
