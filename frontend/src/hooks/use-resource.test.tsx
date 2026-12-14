import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useResource } from "./use-resource";
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
const response = (data: unknown) => ({ ok: true, json: async () => data });
it("does not carry a previous trip's error into a new pending request", async () => {
  let complete!: (data: unknown) => void;
  const fetcher = vi
    .fn()
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
  vi.stubGlobal("fetch", fetcher);
  const { result, rerender } = renderHook(
    ({ url }) => useResource<{ id: string }>(url),
    { initialProps: { url: "/a" } },
  );
  await waitFor(() => expect(result.current.error).toContain("无法连接"));
  rerender({ url: "/b" });
  expect(result.current.error).toBeUndefined();
  expect(result.current.loading).toBe(true);
  await act(async () => complete(response({ id: "b" })));
  expect(result.current.data?.id).toBe("b");
});
it("aborts navigation and ignores a late result from the previous trip", async () => {
  const resolvers: ((value: unknown) => void)[] = [],
    fetcher = vi.fn(() => new Promise((resolve) => resolvers.push(resolve)));
  vi.stubGlobal("fetch", fetcher);
  const { result, rerender } = renderHook(
    ({ url }) => useResource<{ id: string }>(url),
    { initialProps: { url: "/a" } },
  );
  rerender({ url: "/b" });
  expect(
    (fetcher.mock.calls[0] as unknown as [string, { signal: AbortSignal }])[1]
      .signal.aborted,
  ).toBe(true);
  await act(async () => resolvers[1](response({ id: "b" })));
  expect(result.current.data?.id).toBe("b");
  await act(async () => resolvers[0](response({ id: "a" })));
  expect(result.current.data?.id).toBe("b");
});
it("retains captured data after refresh failure and clears the error on recovery", async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(response({ id: "a" }))
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockResolvedValueOnce(response({ id: "b" }));
  vi.stubGlobal("fetch", fetcher);
  const { result } = renderHook(() => useResource<{ id: string }>("/state"));
  await waitFor(() => expect(result.current.data?.id).toBe("a"));
  act(() => result.current.reload());
  await waitFor(() => expect(result.current.error).toContain("无法连接"));
  expect(result.current.data?.id).toBe("a");
  act(() => result.current.reload());
  await waitFor(() => expect(result.current.data?.id).toBe("b"));
  expect(result.current.error).toBeUndefined();
});
it("does not overlap polling and removes timers on unmount", async () => {
  vi.useFakeTimers();
  const fetcher = vi.fn(
    (_url, options) =>
      new Promise((_resolve, reject) =>
        options.signal.addEventListener("abort", () =>
          reject(new DOMException("Aborted", "AbortError")),
        ),
      ),
  );
  vi.stubGlobal("fetch", fetcher);
  const { unmount } = renderHook(() => useResource("/state", 100));
  await act(async () => vi.advanceTimersByTimeAsync(500));
  expect(fetcher).toHaveBeenCalledTimes(1);
  await act(async () => unmount());
  expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true);
  expect(vi.getTimerCount()).toBe(0);
});
