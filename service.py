"""Install or remove only this project's user-level launchd service."""
import hashlib
import json
import os
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path


def label_for(root):
    return "com.codex.flightmonitor." + hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:10]


def service_status(root):
    label = label_for(root)
    result = subprocess.run(["/bin/launchctl", "print", f"gui/{os.getuid()}/{label}"], capture_output=True, text=True)
    return {"label": label, "installed": result.returncode == 0, "details": result.stdout if result.returncode == 0 else "服务未加载"}


def install_service(root, data_dir, port):
    if sys.platform != "darwin":
        raise ValueError("自动后台安装仅适用于 macOS；其他系统可运行 serve 命令")
    root, data_dir = Path(root).resolve(), Path(data_dir).resolve()
    label = label_for(root)
    installation = Path.home() / "Library" / "Application Support" / "CodexFlightMonitor" / label.rsplit(".", 1)[-1]
    deployed_root, deployed_data = installation / "app", installation / "runtime"
    installation.mkdir(parents=True, exist_ok=True)
    os.chmod(installation, 0o700)
    deployed_root.mkdir(exist_ok=True)
    deployed_data.mkdir(exist_ok=True)
    os.chmod(deployed_data, 0o700)
    # Check the existing JiPiao entry before stopping the running service.
    from monitor.provider_registry import create_quote_service
    provider = create_quote_service(deployed_data)
    provider.ensure_available()
    if hasattr(provider.adapter, "root"):
        source_config = deployed_data / "jipiao-source.json"
        source_config.write_text(json.dumps({"root": str(provider.adapter.root)}, ensure_ascii=False))
        os.chmod(source_config, 0o600)
    if service_status(root)["installed"]:
        subprocess.run(["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{label}"], capture_output=True)
        for _ in range(50):
            if not service_status(root)["installed"]:
                break
            time.sleep(0.1)
    for name in ("monitor", "web", "examples"):
        source = root / name
        if source.exists():
            shutil.copytree(source, deployed_root / name, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in ("app.py", "service.py"):
        shutil.copy2(root / name, deployed_root / name)
    if not (root / "monitor" / "provider.py").exists():
        (deployed_root / "monitor" / "provider.py").unlink(missing_ok=True)
    if not (deployed_data / "monitor.sqlite").exists() and (data_dir / "monitor.sqlite").exists():
        with sqlite3.connect(data_dir / "monitor.sqlite") as source_db, sqlite3.connect(deployed_data / "monitor.sqlite") as target_db:
            source_db.backup(target_db)
    target = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    target.parent.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(data_dir, 0o700)
    plist = {"Label": label, "ProgramArguments": [sys.executable, str(deployed_root / "app.py"), "serve", "--data-dir", str(deployed_data), "--port", str(port)], "WorkingDirectory": str(deployed_root), "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10, "EnvironmentVariables": {"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}, "StandardOutPath": str(deployed_data / "launchd.stdout.log"), "StandardErrorPath": str(deployed_data / "launchd.stderr.log")}
    target.write_bytes(plistlib.dumps(plist))
    os.chmod(target, 0o600)
    subprocess.run(["/bin/launchctl", "enable", f"gui/{os.getuid()}/{label}"], check=True)
    for attempt in range(10):
        result = subprocess.run(["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}", str(target)], capture_output=True, text=True)
        if result.returncode == 0:
            break
        if result.returncode != 5 or service_status(root)["installed"]:
            break
        time.sleep(0.2 * (attempt + 1))
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "后台服务加载失败")
    return {"label": label, "plist": str(target), "url": f"http://127.0.0.1:{port}", "data_dir": str(deployed_data), "installed_app": str(deployed_root)}


def uninstall_service(root):
    label = label_for(root)
    target = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    subprocess.run(["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{label}"], capture_output=True)
    if target.exists():
        target.unlink()
    return {"label": label, "status": "uninstalled", "data_preserved": True}
