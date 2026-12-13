import { afterEach, describe, expect, it, vi } from "vitest";
import { API_URL, api, getJobs, getManualJobs, updateJob } from "@/lib/api";
import { gulfLabel, regionFromParams } from "@/lib/region";

function answer(status, body) {
  return vi.fn().mockResolvedValue({
    ok: status < 400,
    status,
    json: () => (body === undefined ? Promise.reject(new Error("no JSON")) : Promise.resolve(body)),
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("api()", () => {
  it("GET: no body, no special header, never cached", async () => {
    const fetch = answer(200, { ok: 1 });
    vi.stubGlobal("fetch", fetch);
    expect(await api("/stats")).toEqual({ ok: 1 });
    const [url, options] = fetch.mock.calls[0];
    expect(url).toBe(`${API_URL}/stats`);
    expect(options).toMatchObject({ method: "GET", cache: "no-store", body: undefined });
    expect(options.headers).toEqual({});
  });

  it("changes send JSON and the X-Job-Agent header the backend requires", async () => {
    const fetch = answer(200, { id: 3 });
    vi.stubGlobal("fetch", fetch);
    await updateJob(3, { status: "rejected" });
    const [url, options] = fetch.mock.calls[0];
    expect(url).toBe(`${API_URL}/jobs/3`);
    expect(options.method).toBe("PATCH");
    expect(options.headers).toEqual({ "Content-Type": "application/json", "X-Job-Agent": "1" });
    expect(JSON.parse(options.body)).toEqual({ status: "rejected" });
  });

  it("shows FastAPI's error text", async () => {
    vi.stubGlobal("fetch", answer(409, { detail: "This email was already sent" }));
    await expect(api("/jobs/1/approve", { method: "POST" })).rejects.toThrow("This email was already sent");
  });

  it("shows validation errors field by field", async () => {
    vi.stubGlobal(
      "fetch",
      answer(422, {
        detail: [
          { loc: ["body", "subject"], msg: "too short" },
          { loc: ["body", "body"], msg: "missing" },
        ],
      }),
    );
    await expect(api("/drafts/1", { method: "PUT", body: {} })).rejects.toThrow(
      "subject: too short, body: missing",
    );
  });

  it("a non-JSON error still has a message", async () => {
    vi.stubGlobal("fetch", answer(502));
    await expect(api("/stats")).rejects.toThrow("Request failed (HTTP 502)");
  });

  it("backend down: a clear message, not 'Failed to fetch'", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api("/stats")).rejects.toThrow(`Cannot reach the backend at ${API_URL}. Is it running?`);
  });

  it("the apply-manually list asks for the time range only when there is one", async () => {
    const fetch = answer(200, { items: [], total: 0 });
    vi.stubGlobal("fetch", fetch);
    await getManualJobs(7, 2, 20);
    await getManualJobs(null, 1, 20);
    await getManualJobs(null, 1, 20, { region: "gulf" });
    await getManualJobs(null, 1, 20, { region: "Saudi Arabia" });
    await getJobs("", 1, 20, { region: "india" });
    expect(fetch.mock.calls.map((c) => c[0].replace(API_URL, ""))).toEqual([
      "/jobs?status=apply_manually&page=2&limit=20&days=7",
      "/jobs?status=apply_manually&page=1&limit=20",
      "/jobs?status=apply_manually&page=1&limit=20&region=gulf",
      "/jobs?status=apply_manually&page=1&limit=20&country=Saudi%20Arabia",
      "/jobs?page=1&limit=20&region=india",
    ]);
  });
});

describe("Gulf regions", () => {
  it("labels a Gulf job with its country and tier, and nothing for India", () => {
    expect(gulfLabel({ country: "Qatar", gulf_tier: 1 })).toBe("Qatar · Tier 1 developer");
    expect(gulfLabel({ country: "UAE", gulf_tier: 3 })).toBe("UAE · Tier 3 office computer");
    expect(gulfLabel({ country: "UAE", gulf_tier: null })).toBe("UAE");
    expect(gulfLabel({ country: null })).toBeNull();
  });

  it("reads the filter from the URL, ignoring unknown values", () => {
    expect(regionFromParams(new URLSearchParams("region=gulf"))).toBe("gulf");
    expect(regionFromParams(new URLSearchParams("country=UAE"))).toBe("UAE");
    expect(regionFromParams(new URLSearchParams("country=Mars"))).toBe("");
    expect(regionFromParams(new URLSearchParams(""))).toBe("");
  });
});
