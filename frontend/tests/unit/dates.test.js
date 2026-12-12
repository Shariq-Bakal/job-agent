import { describe, expect, it } from "vitest";
import { isToday, parseUtc, postedLabel } from "@/lib/dates";

describe("parseUtc", () => {
  it("reads a date without a zone as UTC (the backend sends them like that)", () => {
    expect(parseUtc("2026-12-12T01:32:27").toISOString()).toBe("2026-12-12T01:32:27.000Z");
  });
  it("keeps an explicit zone", () => {
    expect(parseUtc("2026-12-12T07:02:27+05:30").toISOString()).toBe("2026-12-12T01:32:27.000Z");
    expect(parseUtc("2026-12-12T01:32:27Z").toISOString()).toBe("2026-12-12T01:32:27.000Z");
  });
  it("is null for no date", () => {
    expect(parseUtc(null)).toBeNull();
    expect(parseUtc("")).toBeNull();
  });
});

describe("postedLabel", () => {
  const now = new Date(2026, 11, 12, 15, 0); // 12 Dec 2026, 3 pm local time
  const daysAgo = (n) => new Date(2026, 11, 12 - n, 10, 0).toISOString();

  it.each([
    [0, "today"],
    [1, "yesterday"],
    [3, "3 days ago"],
    [13, "13 days ago"],
  ])("%i days ago -> %s", (n, label) => {
    expect(postedLabel(daysAgo(n), now)).toBe(label);
  });
  it("shows the date for older jobs", () => {
    expect(postedLabel(daysAgo(20), now)).toBe(new Date(2026, 10, 22, 10).toLocaleDateString());
  });
  it("is empty without a date", () => {
    expect(postedLabel(null, now)).toBe("");
  });
  it("isToday follows the local day", () => {
    expect(isToday(daysAgo(0), now)).toBe(true);
    expect(isToday(daysAgo(1), now)).toBe(false);
    expect(isToday(null, now)).toBe(false);
  });
});
