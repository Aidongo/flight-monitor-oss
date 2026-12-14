"""Anonymous macOS browser supplement; only validated shopping data leaves it."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .google_codec import decode_flights, page_url

CABINS = {"economy": 1, "premium_economy": 2, "business": 3, "first": 4}


class BrowserAccessError(ValueError):
    pass


class GoogleBrowser:
    def __init__(self, data_dir, timeout=40):
        self.directory = Path(data_dir) / "google-browser"
        self.source = Path(__file__).with_suffix(".swift")
        self.binary = self.directory / "collector"
        self.timeout = timeout
        self.lock = threading.Lock()

    def prepare(self):
        if sys.platform != "darwin":
            raise ValueError("Google 页面补价目前需要 macOS 系统浏览器")
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        stamp = self.directory / "source.sha256"
        if self.binary.is_file() and stamp.is_file() and stamp.read_text() == digest:
            return
        compiler = shutil.which("swiftc") or "/usr/bin/swiftc"
        if not Path(compiler).is_file():
            raise ValueError("系统浏览器补价组件需要 Swift 编译器（Xcode Command Line Tools）")
        self.directory.mkdir(parents=True, exist_ok=True)
        os.chmod(self.directory, 0o700)
        temporary = self.directory / ("collector-build-" + str(os.getpid()))
        try:
            result = subprocess.run([compiler, str(self.source), "-o", str(temporary)], capture_output=True, timeout=60)
            if result.returncode:
                raise ValueError("系统浏览器补价组件编译失败")
            os.chmod(temporary, 0o700)
            os.replace(temporary, self.binary)
            stamp.write_text(digest)
            os.chmod(stamp, 0o600)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def decode_reply(reply, job):
        status = reply.get("status")
        if status in (403, 429):
            raise BrowserAccessError(f"Google 页面补价被拒绝或限制（HTTP {status}），已暂停请求 5 分钟")
        if status != 200 or not isinstance(reply.get("text"), str):
            raise ValueError(str(reply.get("error") or "Google 页面补价未返回接口报价")[:200])
        query = reply.get("query")
        expected = {"one_way": 2, "cabin": CABINS[job["cabin"]], "passengers": [1, 0, 0, 0], "segments": [{"origin": job["origin"]["airports"], "destination": job["destination"]["airports"], "date": job["date"]}]}
        numeric = isinstance(query, dict) and type(query.get("one_way")) is int and type(query.get("cabin")) is int and isinstance(query.get("passengers"), list) and all(type(value) is int for value in query["passengers"])
        if not numeric or query != expected or job["adults"] != 1:
            raise ValueError("Google 页面补价的航线、日期、人数或舱位与监控条件不一致")
        parsed = decode_flights(reply["text"], job["origin"]["airports"], job["destination"]["airports"], job["date"], CABINS[job["cabin"]])
        parsed["browser_elapsed_ms"] = reply.get("elapsed_ms")
        return parsed

    def __call__(self, job, cancelled=None):
        while not self.lock.acquire(timeout=0.2):
            if cancelled and cancelled():
                return None
        try:
            if cancelled and cancelled():
                return None
            self.prepare()
            if cancelled and cancelled():
                return None
            request = {"url": page_url(job["origin"]["airports"], job["destination"]["airports"], job["date"], CABINS[job["cabin"]]), "timeout": self.timeout}
            process = subprocess.Popen([str(self.binary), json.dumps(request)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
            deadline = time.monotonic() + self.timeout + 5
            try:
                while True:
                    if cancelled and cancelled():
                        return None
                    if time.monotonic() >= deadline:
                        raise ValueError("Google 页面补价等待超时")
                    try:
                        output, _ = process.communicate(timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                if len(output) > 4000000:
                    raise ValueError("Google 页面补价响应超出安全解析范围")
                try:
                    reply = json.loads(output.decode("utf-8"))
                except (ValueError, UnicodeError):
                    raise ValueError("Google 页面补价未返回可解析的接口数据") from None
                return self.decode_reply(reply, job)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()
        finally:
            self.lock.release()
