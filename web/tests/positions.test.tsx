import { describe, expect, it } from "vitest";
import { band, daysLeft, statusHistory } from "@/lib/positions";

describe("positions helpers", () => {
  it("bands scores like the tracker colours", () => {
    expect([band(85), band(70), band(69), band(50), band(49), band(35), band(null)]).toEqual(
      ["green", "green", "yellow", "yellow", "orange", "orange", "none"]);
  });
  it("counts days left", () => {
    const today = new Date(2026, 10, 17);
    expect(daysLeft("2026-11-20", today)).toBe(3);
    expect(daysLeft("2026-11-16", today)).toBe(-1);
    expect(daysLeft(null, today)).toBeNull();
  });
  it("splits the status history", () => {
    expect(statusHistory("2026-11-17: CLOSED by you. | 2026-11-16: NEW. Found on FindAPhD")).toEqual([
      { date: "2026-11-17", text: "CLOSED by you." },
      { date: "2026-11-16", text: "NEW. Found on FindAPhD" },
    ]);
  });
});
