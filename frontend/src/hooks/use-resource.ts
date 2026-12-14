import { useCallback, useEffect, useState } from "react";
import { request } from "@/lib/api";

export function useResource<T>(
  url: string | null,
  interval = 0,
  refreshKey = 0,
) {
  const [version, setVersion] = useState(0),
    [state, setState] = useState<{
      url: string | null;
      data?: T;
      error?: string;
      loading: boolean;
    }>({ url: null, loading: Boolean(url) });
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  useEffect(() => {
    if (!url) return;
    let active = true,
      busy = false;
    const controller = new AbortController();
    async function load() {
      if (!active || busy) return;
      busy = true;
      setState((old) => ({
        ...old,
        url,
        data: old.url === url ? old.data : undefined,
        error: old.url === url ? old.error : undefined,
        loading: true,
      }));
      try {
        const data = await request<T>(url!, { signal: controller.signal });
        if (active) setState({ url, data, loading: false });
      } catch (error) {
        if (active && !controller.signal.aborted)
          setState((old) => ({
            ...old,
            url,
            error: (error as Error).message,
            loading: false,
          }));
      } finally {
        busy = false;
      }
    }
    void load();
    const timer = interval ? setInterval(() => void load(), interval) : null;
    return () => {
      active = false;
      controller.abort();
      if (timer) clearInterval(timer);
    };
  }, [url, interval, refreshKey, version]);
  return {
    data: state.url === url ? state.data : undefined,
    error: state.url === url ? state.error : undefined,
    loading: !!url && (state.url !== url || state.loading),
    reload,
  };
}
