import {
  PanelLeftClose,
  PanelLeftOpen,
  LayoutGrid,
  Plus,
  Plane,
  Settings,
  RefreshCw,
  Menu,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog } from "./common";
import { useState } from "react";
import { useApp } from "@/lib/context";

export function Navigation({
  collapsed,
  onCollapse,
  online,
  refreshing,
  onSettings,
}: {
  collapsed: boolean;
  onCollapse(): void;
  online: boolean;
  refreshing: boolean;
  onSettings(): void;
}) {
  const app = useApp(),
    [mobileOpen, setMobileOpen] = useState(false);
  const select = (trip: string | null) => {
    app.navigate({ trip, revision: null, unit: null });
    setMobileOpen(false);
  };
  const links = (
    <>
      <button
        className="nav-link overview-link"
        aria-current={!app.navigation.trip ? "page" : undefined}
        onClick={() => select(null)}
      >
        <LayoutGrid size={18} />
        <span>行程总览</span>
        <small>{app.state.trips.length}</small>
      </button>
      {app.state.trips.map((trip) => (
        <button
          className="nav-trip"
          key={trip.id}
          aria-current={app.navigation.trip === trip.id ? "page" : undefined}
          onClick={() => select(trip.id)}
        >
          <span>{trip.title}</span>
          <small>{trip.config.legs.map((l) => l.date).join(" — ")}</small>
          <i className={trip.status === "active" ? "on" : ""} />
        </button>
      ))}
    </>
  );
  return (
    <>
      <header className="topbar">
        <div className="brand-group">
          <Button
            className="mobile-nav-toggle"
            variant="ghost"
            size="icon"
            aria-label="选择行程"
            onClick={() => setMobileOpen(true)}
          >
            <Menu size={20} />
          </Button>
          <a
            href="#"
            className="brand"
            onClick={(e) => {
              e.preventDefault();
              select(null);
            }}
          >
            <span className="brand-mark">
              <Plane size={23} />
            </span>
            <strong>机票监控</strong>
          </a>
        </div>
        <div className="topbar-actions">
          <span className={online ? "connection online" : "connection offline"}>
            <i />
            {online ? "本地服务已连接" : "连接中断"}
          </span>
          <Button
            variant="ghost"
            className="refresh-action"
            aria-label="刷新"
            disabled={refreshing}
            onClick={app.refresh}
          >
            <RefreshCw size={16} className={refreshing ? "animate-spin" : ""} />
            <span>刷新</span>
          </Button>
          <Button variant="ghost" aria-label="设置" onClick={onSettings}>
            <Settings size={17} />
            <span>设置</span>
          </Button>
          <Button
            variant="outline"
            aria-label="新建行程"
            onClick={() => app.edit()}
          >
            <Plus size={17} />
            <span>新建行程</span>
          </Button>
        </div>
      </header>
      <aside
        className={collapsed ? "sidebar collapsed" : "sidebar"}
        aria-label="我的行程"
      >
        <div className="sidebar-top">
          <span>我的行程</span>
          <Button
            variant="ghost"
            size="icon"
            aria-label={collapsed ? "展开侧边栏" : "收起侧边栏"}
            aria-expanded={!collapsed}
            onClick={onCollapse}
          >
            {collapsed ? (
              <PanelLeftOpen size={18} />
            ) : (
              <PanelLeftClose size={18} />
            )}
          </Button>
        </div>
        {collapsed ? (
          <div className="sidebar-rail">
            <Button
              variant="ghost"
              size="icon"
              aria-label="行程总览"
              onClick={() => select(null)}
            >
              <LayoutGrid size={19} />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label="新建行程"
              onClick={() => app.edit()}
            >
              <Plus size={20} />
            </Button>
          </div>
        ) : (
          <>
            <nav aria-label="选择行程">{links}</nav>
            <div className="sidebar-bottom">
              <span>只提醒历史新低</span>
              <small>首次有效报价建立基线</small>
            </div>
          </>
        )}
      </aside>
      <Dialog
        open={mobileOpen}
        onClose={() => setMobileOpen(false)}
        title="我的行程"
      >
        <nav className="mobile-trip-list">{links}</nav>
      </Dialog>
    </>
  );
}
