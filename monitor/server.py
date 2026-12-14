"""Loopback-only management API with same-origin mutation checks."""
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .model import CITIES, DEFAULT_WINDOWS, iso, normalize_config, make_jobs, route_key
from .contracts import TripConflict
from .route_validation import precheck

LOG = logging.getLogger("flight-monitor")


def make_server(store, settings, engine, notifier, root, port=8931):
    web = Path(root) / "web"
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{host}" for host in hosts}

    class Handler(BaseHTTPRequestHandler):
        server_version = "FlightMonitor/1.0"

        def log_message(self, fmt, *args):
            # Request bodies and credentials are never logged.
            LOG.info("http %s %s", self.command, urlparse(self.path).path)

        def send(self, status, payload, content_type="application/json; charset=utf-8"):
            data = json.dumps(payload, ensure_ascii=False).encode() if isinstance(payload, (dict, list)) else payload
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(data)

        def check(self, mutation=False):
            if self.headers.get("Host") not in hosts:
                raise PermissionError("仅接受本机管理地址")
            if mutation:
                if self.headers.get("X-Flight-Monitor") != "1":
                    raise PermissionError("缺少管理请求标识")
                origin = self.headers.get("Origin")
                if origin and origin not in origins:
                    raise PermissionError("不接受跨站写入请求")

        def body(self):
            size = int(self.headers.get("Content-Length", "0"))
            if size < 0 or size > 1048576:
                raise ValueError("请求内容过大")
            return json.loads(self.rfile.read(size) or b"{}")

        def preview(self, payload):
            try:
                config = normalize_config({**payload, "data_source": store.data_source})
                if getattr(getattr(engine, "provider", None), "validation_required", False):
                    engine.validate_config(config)
                    pending = precheck(config, engine.provider.capabilities_data)
                    result = {"valid": True, "errors": [], "warnings": pending or [{"code": "ROUTE_VALIDATION_REQUIRED", "message": "保存后需实际验证航线；通过后才能启用监控"}],
                              "needs_route_validation": True, "can_enable": False}
                else:
                    result = engine.preflight(config) if hasattr(engine, "preflight") else {"valid": True, "errors": [], "warnings": []}
                jobs = make_jobs(config, include_expired=True)
                return {**result, "change": store.preview_change(config, payload.get("trip_id")),
                        "bucket_count": len(jobs), "route_count": len({route_key(job) for job in jobs})}
            except (ValueError, KeyError, TypeError) as error:
                return {"valid": False, "errors": [{"code": "INVALID_CONFIGURATION", "message": str(error)}], "warnings": [],
                        "change": {"changes_comparison": False, "changes_labels": False, "will_pause": False, "new_baseline": False},
                        "bucket_count": 0, "route_count": 0}

        def assert_startable(self, config, trip_id=None):
            if hasattr(engine, "assert_route_validated"):
                engine.assert_route_validated(config, trip_id)
            result = engine.preflight(config) if hasattr(engine, "preflight") else {"valid": True}
            if not result["valid"]:
                raise ValueError("；".join(e["message"] for e in result["errors"]))
            if hasattr(engine, "ensure_available"):
                engine.ensure_available()

        def do_GET(self):
            try:
                self.check()
                path = urlparse(self.path).path
                if path == "/api/state":
                    self.send(200, {"now": iso(), "settings": settings.public(), "trips": store.list_trips(), "notifications": store.notifications()})
                elif path == "/api/catalog":
                    self.send(200, {"cities": CITIES, "windows": DEFAULT_WINDOWS})
                elif path == "/api/trips/deleted":
                    self.send(200, {"trips": store.list_deleted_trips()})
                elif path.startswith("/api/trips/"):
                    parts = path.strip("/").split("/")
                    trip_id = parts[2]
                    query = parse_qs(urlparse(self.path).query)
                    param = lambda name, default=None: query.get(name, [default])[0]
                    value = param("revision")
                    revision = int(value) if value is not None else None
                    if len(parts) == 4 and parts[3] == "history":
                        self.send(200, store.history_page(trip_id, revision, param("page", 1), param("page_size", 10), param("date_from"), param("date_to")))
                    elif len(parts) == 4 and parts[3] == "route-validation":
                        self.send(200, {"route_validation": store.route_validation(trip_id)})
                    elif len(parts) == 4 and parts[3] == "notifications":
                        self.send(200, store.notification_page(trip_id, revision, param("scope", "current"), param("page", 1), param("page_size", 20)))
                    elif len(parts) == 4 and parts[3] == "series":
                        self.send(200, store.price_series(trip_id, param("unit_key"), revision, param("date_from"), param("date_to")))
                    elif len(parts) == 3:
                        detail = store.detail(trip_id, revision)
                        if param("notifications_scope") == "all":
                            detail["notifications"] = store.notifications(trip_id)
                        self.send(200, detail)
                    else:
                        self.send(404, {"error": "接口不存在"})
                elif path in ("/", "/web/index.html", "/web/app.js", "/web/style.css", "/web/itinerary.js", "/web/quote-layout.js", "/web/ui-lifecycle.js"):
                    name = "index.html" if path == "/" else path.split("/")[-1]
                    mime = {"index.html": "text/html; charset=utf-8", "app.js": "text/javascript; charset=utf-8", "style.css": "text/css; charset=utf-8", "itinerary.js": "text/javascript; charset=utf-8", "quote-layout.js": "text/javascript; charset=utf-8", "ui-lifecycle.js": "text/javascript; charset=utf-8"}[name]
                    self.send(200, (web / name).read_bytes(), mime)
                else:
                    self.send(404, {"error": "页面不存在"})
            except PermissionError as error:
                self.send(403, {"error": str(error)})
            except ValueError as error:
                self.send(404, {"error": str(error)})
            except Exception:
                LOG.exception("GET handler failed")
                self.send(500, {"error": "读取失败，请查看运行日志"})

        def mutation(self):
            try:
                self.check(True)
                path = urlparse(self.path).path
                payload = self.body()
                if path == "/api/trips/validate" and self.command == "POST":
                    self.send(200, self.preview(payload))
                    return
                if path == "/api/trips" or self.command == "PUT":
                    if payload.get("data_source", store.data_source) != store.data_source:
                        raise ValueError("该报价来源不是当前实时配置；旧来源仅供历史查看")
                    payload = {**payload, "data_source": store.data_source}
                if path == "/api/trips" and self.command == "POST":
                    config = normalize_config(payload)
                    engine.validate_config(config)
                    start = payload.get("start", False)
                    if type(start) is not bool:
                        raise ValueError("启动参数应为布尔值")
                    if start:
                        self.assert_startable(config)
                    self.send(201, {"trip": store.save_trip(payload, start=start)})
                elif path == "/api/notify-test" and self.command == "POST":
                    try:
                        status = notifier.send({"title": "机票监控通知测试", "body": "本机提醒通道已提交测试通知，请在通知中心查看。"})
                        self.send(200, {"status": status, "message": "测试通知已提交系统；实际展示受系统通知设置影响"})
                    except Exception as error:
                        self.send(200, {"status": "failed", "message": str(error)})
                elif path.startswith("/api/trips/"):
                    parts = path.strip("/").split("/")
                    trip_id = parts[2]
                    if self.command == "DELETE" and len(parts) == 3:
                        self.send(200, store.delete_trip(trip_id))
                        return
                    if self.command == "POST" and len(parts) == 4 and parts[3] == "restore":
                        self.send(200, {"trip": store.restore_trip(trip_id)})
                        return
                    store.get_trip(trip_id)
                    if self.command == "PUT" and len(parts) == 3:
                        config = normalize_config(payload)
                        engine.validate_config(config)
                        start = payload.get("start", False)
                        if type(start) is not bool:
                            raise ValueError("启动参数应为布尔值")
                        if start:
                            self.assert_startable(config, trip_id)
                        self.send(200, {"trip": store.save_trip(payload, trip_id, start=start)})
                    elif self.command == "POST" and len(parts) == 4:
                        action = parts[3]
                        if action == "route-validation":
                            state = engine.launch_route_validation(trip_id)
                            self.send(202, {"route_validation": state})
                        elif action == "run":
                            run_id = engine.launch(trip_id, manual=True)
                            self.send(202, {"trip": store.get_trip(trip_id), "run_id": run_id})
                        elif action in ("start", "pause", "resume", "stop"):
                            if action in ("start", "resume"):
                                self.assert_startable(store.get_trip(trip_id)["config"], trip_id)
                            status = {"start": "active", "resume": "active", "pause": "paused", "stop": "stopped"}[action]
                            self.send(200, {"trip": store.change_status(trip_id, status)})
                        else:
                            raise ValueError("未知操作")
                    else:
                        self.send(404, {"error": "接口不存在"})
                else:
                    self.send(404, {"error": "接口不存在"})
            except PermissionError as error:
                self.send(403, {"error": str(error)})
            except TripConflict as error:
                self.send(409, {"error": str(error)})
            except (ValueError, KeyError, TypeError) as error:
                self.send(400, {"error": str(error)})
            except Exception:
                LOG.exception("Mutation handler failed")
                self.send(500, {"error": "操作失败，请查看运行日志"})

        do_POST = mutation
        do_PUT = mutation
        do_DELETE = mutation

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    actual_port = server.server_address[1]
    hosts.clear()
    hosts.update({f"127.0.0.1:{actual_port}", f"localhost:{actual_port}"})
    origins.clear()
    origins.update(f"http://{host}" for host in hosts)
    server.daemon_threads = True
    return server
