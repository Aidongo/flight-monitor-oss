import {
  Component,
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Navigation } from "@/components/navigation";
import { Notice } from "@/components/common";
import { SettingsDialog } from "@/components/settings-dialog";
import { Overview } from "@/components/trips/overview";
import { TripDetail } from "@/components/trips/detail";
import { TripEditor } from "@/components/trips/editor";
import { DeleteDialog } from "@/components/trips/delete-dialog";
import { useResource } from "@/hooks/use-resource";
import { AppContext, type AppContextValue } from "@/lib/context";
import { lifecycle } from "@/lib/domain";
import { defaultWindows } from "@/lib/format";
import {
  navigationHash,
  parseHash,
  type Navigation as NavigationValue,
} from "@/lib/navigation";
import { request, tripPath } from "@/lib/api";
import type { Catalog, RouteValidation, State, Trip } from "@/lib/types";
const initialState: State = { settings: {}, trips: [], notifications: [] };
const emptyCatalog: Catalog = { cities: [], windows: defaultWindows };
export default function App() {
  const [navigation, setNavigation] = useState<NavigationValue>(() =>
      parseHash(window.location.hash),
    ),
    [refreshKey, setRefreshKey] = useState(0),
    [collapsed, setCollapsed] = useState(() =>
      lifecycle.readSidebarCollapsed(() => window.localStorage),
    ),
    [settingsOpen, setSettingsOpen] = useState(false),
    [editor, setEditor] = useState<{ trip?: Trip; sequence: number } | null>(
      null,
    ),
    [deleting, setDeleting] = useState<Trip | null>(null),
    [toast, setToast] = useState(""),
    [pending, setPending] = useState<Set<string>>(new Set()),
    inFlight = useRef(new Set<string>()),
    editorSequence = useRef(0);
  const stateResource = useResource<State>("/api/state", 10000, refreshKey),
    catalogResource = useResource<Catalog>("/api/catalog"),
    state = stateResource.data || initialState,
    catalog = catalogResource.data || emptyCatalog;
  useEffect(() => {
    const handler = () => setNavigation(parseHash(window.location.hash));
    window.addEventListener("popstate", handler);
    window.addEventListener("hashchange", handler);
    return () => {
      window.removeEventListener("popstate", handler);
      window.removeEventListener("hashchange", handler);
    };
  }, []);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(""), 6500);
    return () => clearTimeout(timer);
  }, [toast]);
  const refresh = useCallback(() => setRefreshKey((v) => v + 1), []),
    notify = useCallback((message: string) => setToast(message), []);
  const navigate = useCallback((value: NavigationValue) => {
    const hash = navigationHash(value);
    if (window.location.hash !== hash)
      window.history.pushState(
        null,
        "",
        `${window.location.pathname}${window.location.search}${hash}`,
      );
    setNavigation(value);
  }, []);
  const edit = (trip?: Trip) => {
    if (!catalogResource.data) {
      catalogResource.reload();
      notify("城市目录尚未读取完成，请稍后重试。");
      return;
    }
    if (trip?.is_historical) {
      notify("历史配置只读，请切换当前配置。");
      return;
    }
    setEditor({ trip, sequence: ++editorSequence.current });
  };
  const action = async (trip: Trip, actionName: string) => {
    if (inFlight.current.has(trip.id) || trip.is_historical) return;
    inFlight.current.add(trip.id);
    setPending(new Set(inFlight.current));
    try {
      const result = await request<{
        route_validation?: RouteValidation;
        trip?: Trip;
        run_id?: string;
      }>(tripPath(trip.id, `/${actionName}`), { method: "POST", body: {} });
      if (actionName === "route-validation" && !result.route_validation)
        throw new Error("服务未返回验证状态，请刷新后确认。");
      notify(
        actionName === "route-validation"
          ? result.route_validation?.status === "passed"
            ? "航线验证通过，可以启用监控。"
            : "已开始验证航线，结果会自动更新；监控尚未启用。"
          : (
              {
                run: "已提交一次询价，结果会自动更新。",
                start: "监控已启用。",
                resume: "监控已恢复。",
                pause: "后续查询已暂停。",
                stop: "监控已停止，历史记录保留。",
              } as Record<string, string>
            )[actionName] || "操作已提交。",
      );
    } catch (e) {
      notify((e as Error).message);
    } finally {
      inFlight.current.delete(trip.id);
      setPending(new Set(inFlight.current));
      refresh();
    }
  };
  const value: AppContextValue = {
    state,
    settings: state.settings,
    catalog,
    navigation,
    refreshKey,
    refresh,
    notify,
    navigate,
    edit,
    remove: setDeleting,
    action,
    pending,
  };
  return (
    <AppContext.Provider value={value}>
      <a className="skip-link" href="#main-content">
        跳到主要内容
      </a>
      <div className={collapsed ? "app-shell collapsed" : "app-shell"}>
        <Navigation
          collapsed={collapsed}
          onCollapse={() =>
            setCollapsed((v) => {
              lifecycle.saveSidebarCollapsed(!v, () => window.localStorage);
              return !v;
            })
          }
          online={Boolean(stateResource.data && !stateResource.error)}
          refreshing={stateResource.loading}
          onSettings={() => setSettingsOpen(true)}
        />
        <main id="main-content" tabIndex={-1}>
          {stateResource.error && (
            <Notice tone="danger">
              服务连接异常：{stateResource.error}
              {stateResource.data
                ? "。保留上次读取的数据，报价以采集时间为准。"
                : "。尚未读取到行程数据。"}
              <Button variant="ghost" onClick={refresh}>
                重试
              </Button>
            </Notice>
          )}
          {!stateResource.data ? (
            stateResource.loading ? (
              <div
                className="page-skeleton"
                aria-label="正在读取行程"
                role="status"
              >
                <Skeleton className="h-8 w-60" />
                <Skeleton className="h-40 w-full" />
                <Skeleton className="h-40 w-full" />
              </div>
            ) : null
          ) : navigation.trip ? (
            <TripDetail key={navigation.trip} />
          ) : (
            <Overview />
          )}
        </main>
      </div>
      {toast && (
        <div className="toast" role="status" aria-live="polite">
          {toast}
          <Button
            variant="ghost"
            size="icon"
            aria-label="关闭消息"
            onClick={() => setToast("")}
          >
            ×
          </Button>
        </div>
      )}
      <SettingsDialog
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
      />
      {editor && (
        <TripEditor
          key={editor.sequence}
          open
          trip={editor.trip}
          onClose={() => setEditor(null)}
          onSaved={async (saved, verify) => {
            setEditor(null);
            refresh();
            navigate({ trip: saved.id, revision: null, unit: null });
            notify(
              editor.trip && saved.revision > editor.trip.revision
                ? "已保存，监控暂停；新配置需重新验证后启用。"
                : saved.status === "active"
                  ? "配置已保存，监控继续。"
                  : "行程已保存，尚未启用监控。",
            );
            if (verify) await action(saved, "route-validation");
          }}
        />
      )}
      {deleting && (
        <DeleteDialog
          key={deleting.id}
          trip={deleting}
          onClose={() => setDeleting(null)}
        />
      )}
    </AppContext.Provider>
  );
}
export class AppBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <main className="fatal-error">
        <h1>页面暂时无法显示</h1>
        <p>请重新载入页面。本机监控服务与历史记录保留。</p>
        <Button onClick={() => window.location.reload()}>重新载入</Button>
      </main>
    ) : (
      this.props.children
    );
  }
}
