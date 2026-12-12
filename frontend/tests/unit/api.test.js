import { afterEach, describe, expect, it, vi } from "vitest";
import { API_URL, api, getManualJobs, updateJob } from "@/lib/api";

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
    expect(fetch.mock.calls.map((c) => c[0].replace(API_URL, ""))).toEqual([
      "/jobs?status=apply_manually&page=2&limit=20&days=7",
      "/jobs?status=apply_manually&page=1&limit=20",
    ]);
  });
});
