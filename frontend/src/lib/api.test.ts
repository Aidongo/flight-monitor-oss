import { afterEach, describe, expect, it, vi } from "vitest";
import { queryString, request, tripPath } from "./api";
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
describe("API client", () => {
  it("uses the existing same-origin mutation contract", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValue({ ok: true, json: async () => ({ ok: true }) });
    vi.stubGlobal("fetch", fetcher);
    await request("/api/trips", { method: "POST", body: { start: false } });
    expect(fetcher).toHaveBeenCalledWith(
      "/api/trips",
      expect.objectContaining({
        credentials: "same-origin",
        cache: "no-store",
        headers: expect.objectContaining({
          "X-Flight-Monitor": "1",
          "Content-Type": "application/json",
        }),
        body: '{"start":false}',
      }),
    );
  });
  it("retains server error messages and rejects invalid payloads", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 409,
        json: async () => ({ error: "正在询价，暂不可编辑" }),
      }),
    );
    await expect(request("/api/trips/a")).rejects.toThrow("正在询价");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => {
          throw new Error();
        },
      }),
    );
    await expect(request("/api/state")).rejects.toThrow("未返回有效数据");
  });
  it("labels network failures without treating them as empty data", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    await expect(request("/api/state")).rejects.toThrow("无法连接本地服务");
  });
  it("aborts a timed-out request with an explicit message", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url, options) =>
          new Promise((_resolve, reject) =>
            options.signal.addEventListener("abort", () =>
              reject(new DOMException("Aborted", "AbortError")),
            ),
          ),
      ),
    );
    const pending = request("/api/state");
    const assertion = expect(pending).rejects.toThrow("请求超时");
    await vi.advanceTimersByTimeAsync(20000);
    await assertion;
  });
  it("encodes identifiers and optional parameters", () => {
    expect(tripPath("a/b")).toBe("/api/trips/a%2Fb");
    expect(queryString({ revision: null, unit_key: "a&b", page: 2 })).toBe(
      "unit_key=a%26b&page=2",
    );
  });
});
