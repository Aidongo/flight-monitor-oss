#!/usr/bin/env python3
import argparse
import fcntl
import json
import logging
import os
import signal
import sys
import threading
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def serve(data_dir, port):
    from monitor.engine import Engine
    from monitor.notifier import MacNotifier
    from monitor.provider_registry import create_quote_service
    from monitor.server import make_server
    from monitor.settings import Settings
    from monitor.repository_factory import create_store

    data_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(data_dir, 0o700)
    lock = (data_dir / "server.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError("该运行目录已有后台进程")
    handler = RotatingFileHandler(data_dir / "monitor.log", maxBytes=5000000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[handler])
    provider = create_quote_service(data_dir)
    store, settings = create_store(data_dir, provider.source_id), Settings(data_dir, provider)
    store.recover_interrupted()
    changed = store.use_data_source(provider.source_id)
    if changed:
        logging.info("data_source_changed source=%s trips=%d", provider.source_id, changed)
    notifier = MacNotifier(f"http://127.0.0.1:{port}")
    engine = Engine(store, provider, notifier)
    server = make_server(store, settings, engine, notifier, ROOT, port)
    def shutdown(*_):
        engine.close()
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    engine.start()
    print(f"机票监控管理页：http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    finally:
        engine.close()
        server.server_close()
        lock.close()


def main():
    parser = argparse.ArgumentParser(description="机票价格监控后台")
    parser.add_argument("command", choices=["serve", "install-service", "uninstall-service", "status", "run-once"])
    parser.add_argument("trip_id", nargs="?")
    parser.add_argument("--data-dir", default=os.environ.get("FLIGHTMONITOR_DATA_DIR", str(ROOT.parent.parent / "work" / "flight-monitor-runtime")))
    parser.add_argument("--port", type=int, default=8931)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("端口应在 1024–65535 之间")
    try:
        if args.command == "serve":
            serve(Path(args.data_dir).resolve(), args.port)
            return
        if args.command == "run-once":
            if not args.trip_id:
                parser.error("run-once 需要行程 ID")
            url = f"http://127.0.0.1:{args.port}/api/trips/{args.trip_id}/run"
            request = urllib.request.Request(url, data=b"{}", headers={"Content-Type": "application/json", "X-Flight-Monitor": "1"})
            result = json.load(urllib.request.urlopen(request, timeout=10))
        else:
            import service
            if args.command == "install-service":
                result = service.install_service(ROOT, args.data_dir, args.port)
            elif args.command == "uninstall-service":
                result = service.uninstall_service(ROOT)
            else:
                result = service.service_status(ROOT)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
