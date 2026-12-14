export class ApiError extends Error {
  constructor(
    message: string,
    public status?: number,
  ) {
    super(message);
  }
}
export async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const controller = new AbortController(),
    timer = setTimeout(() => controller.abort(), 20_000);
  const abort = () => controller.abort();
  options.signal?.addEventListener("abort", abort, { once: true });
  if (options.signal?.aborted) controller.abort();
  try {
    const method = options.method || "GET";
    const response = await fetch(path, {
      method,
      headers: {
        Accept: "application/json",
        ...(method !== "GET"
          ? { "Content-Type": "application/json", "X-Flight-Monitor": "1" }
          : {}),
      },
      ...(options.body === undefined
        ? {}
        : { body: JSON.stringify(options.body) }),
      credentials: "same-origin",
      cache: "no-store",
      signal: controller.signal,
    });
    let data;
    try {
      data = await response.json();
    } catch {
      throw new ApiError("本地服务未返回有效数据。", response.status);
    }
    if (!response.ok)
      throw new ApiError(
        data.error || `请求失败（${response.status}）`,
        response.status,
      );
    return data as T;
  } catch (error) {
    if (options.signal?.aborted) throw error;
    if (controller.signal.aborted) throw new ApiError("请求超时，请稍后重试。");
    if (error instanceof TypeError)
      throw new ApiError("无法连接本地服务，请确认服务仍在运行。");
    throw error;
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener("abort", abort);
  }
}
export const tripPath = (id: string, suffix = "") =>
  `/api/trips/${encodeURIComponent(id)}${suffix}`;
export function queryString(
  values: Record<string, string | number | null | undefined>,
) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values))
    if (value !== null && value !== undefined && value !== "")
      params.set(key, String(value));
  return params.toString();
}
