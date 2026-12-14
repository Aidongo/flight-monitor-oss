"""Submit a local OS notification. Submission is not delivery confirmation."""
import subprocess
import sys
from datetime import datetime
from zoneinfo import ZoneInfo
from .contracts import source_label, price_description


class NotificationUnconfirmed(RuntimeError):
    pass


def apple_string(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")


def money(minor):
    whole, cents = divmod(int(minor), 100)
    return f"{whole}.{cents:02d}" if cents else str(whole)


class MacNotifier:
    def __init__(self, dashboard_url="http://127.0.0.1:8931"):
        self.dashboard_url = dashboard_url

    def send(self, payload):
        if sys.platform != "darwin":
            raise RuntimeError("本机系统通知需要 macOS；可查看管理页通知记录")
        title = payload.get("title", "机票价格监控")
        events = payload.get("events", [])
        if events:
            lines = []
            for event in events[:3]:
                job = event["job"]
                quote = event.get("quote", {})
                flights = f"{quote.get('flight_number', '')} {quote.get('departure_time', '')}→{quote.get('arrival_time', '')}"
                price_basis = "每位成人" if quote.get("price_basis") == "per_adult" else ""
                drop = money(event['previous_price_minor'] - event['price_minor'])
                lines.append(f"{job['date']} {job['origin']['name']}→{job['destination']['name']} {job['window']['label']} {'直飞' if job['stops']==0 else '中转1次'} {flights} {price_basis}￥{money(event['previous_price_minor'])}→￥{money(event['price_minor'])}（降￥{drop}）")
            if len(events) > 3:
                lines.append(f"另有 {len(events)-3} 条新低，请查看管理页")
            stamp = events[-1].get("observed_at")
            query_time = datetime.fromisoformat(stamp).astimezone(ZoneInfo("Asia/Shanghai")).strftime("%m-%d %H:%M") if stamp else ""
            sources = " / ".join(sorted({source_label(e.get("quote", {})) for e in events}))
            basis = " / ".join(sorted({price_description(e.get("quote", {})) for e in events}))
            url = self.dashboard_url + ("#trip=" + payload["trip_id"] if payload.get("trip_id") else "")
            lines.append(f"{sources}；{basis}；查询 {query_time}；详情：{url}")
            body = "；".join(lines)
        else:
            body = payload.get("body", "系统通知测试，机票监控后台已连接通知通道。")
        script = f'display notification "{apple_string(body[:600])}" with title "{apple_string(title)}" subtitle "{apple_string(payload.get("trip_title", "机票监控"))}"'
        try:
            result = subprocess.run(["/usr/bin/osascript", "-"], input=script, text=True, capture_output=True, timeout=15)
        except subprocess.TimeoutExpired:
            raise NotificationUnconfirmed("系统通知提交超时，结果未确认；为避免重复，不自动重发")
        if result.returncode:
            raise RuntimeError(result.stderr.strip()[:400] or "系统通知提交失败")
        return "submitted"
