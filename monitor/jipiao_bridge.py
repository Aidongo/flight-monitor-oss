#!/usr/bin/env python3
"""Run with JiPiao's .venv Python and cwd, reuse REGISTRY.safe_fetch.

One request on stdin, one credential-free JSON envelope on stdout. No external
scheduler, notifier, quote cache or database is started. Source profiles stay in
their original directory. Account pages gate quotes before AND after the fetch.
"""
import argparse
import fcntl
import json
import logging
import os
import sys
import time
import types
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from monitor.jipiao_codec import COVERAGE, INTERNATIONAL_COVERAGE, PLATFORMS, PRICE_BASIS, PROBE_AIRPORTS, REASON_LABELS, extract_detail_candidates, international_route, price_minor


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def check_login(crawler, context):
    page = crawler.new_page(context)
    try:
        page.goto("https://m.ctrip.com/webapp/myctrip/" if crawler.name == "ctrip" else "https://m.ly.com/member", wait_until="domcontentloaded")
        try:
            page.get_by_text("全部订单", exact=True).first.wait_for(timeout=15000)
        except Exception:
            pass
        body = page.locator("body").inner_text(timeout=5000)
        prompt = any(s in body for s in ("登录/注册", "登录携程，开启旅程", "请输入手机号码", "请输入手机号"))
        login_page = "h5login" in page.url or "/passport/login" in page.url
        risk = any(s in body for s in ("安全验证", "异常访问", "访问过于频繁"))
        member = "全部订单" in body and (crawler.name == "ctrip" or "我的同程" in body)
        state = "blocked" if risk else "needs_login" if prompt or login_page else "verified" if member else "unknown"
        return {"status": state, "checked_at": stamp(), "member_center_loaded": member, "login_prompt_visible": prompt or login_page, "risk_prompt_visible": risk}
    except Exception as error:
        return {"status": "unknown", "checked_at": stamp(), "error_type": type(error).__name__}
    finally:
        page.close()


def rendered_cards(page, platform):
    """Read only displayed flight-card fields, never account text or credentials."""
    if platform == "ctrip":
        selector, times, price, symbol = ('[class*="FlightListCard_commonCardBox__"]', '[class*="ListCardTime_time__"]', '[class*="PriceComponent_price__"]', '[class*="PriceComponent_currency-symbol__"]')
    else:
        selector, times, price, symbol = ('.f-dir[data-findex]', '.time', '.price-num', '.psign')
    cards = page.locator(selector).evaluate_all("""(elements, selectors) => elements.map(card => {
        const text = card.innerText || '';
        return {
            times: Array.from(card.querySelectorAll(selectors.times)).map(e => (e.innerText || '').trim()),
            price: (card.querySelector(selectors.price)?.innerText || '').trim(),
            currency_symbol: (card.querySelector(selectors.symbol)?.innerText || '').trim(),
            flight_numbers: text.match(/\\b[A-Z0-9]{2}\\d{2,5}\\b/g) || [],
            stops: /中转|经停|(^|\\n)转(\\n|$)/.test(text) ? null : 0,
            unavailable: /售罄|无票|已取消/.test(text)
        };
    })""", {"times": times, "price": price, "symbol": symbol})
    for card in cards:
        card["price_minor"] = price_minor(card.pop("price").replace(",", ""))
    return cards


def fetch(root, request, route_authorized=False):
    envelope = {"schema_version": 1, "request": request, "status": "failed", "provider_status": "unknown_or_failed", "queried_at": stamp(), "finished_at": None,
                "session_status": "unknown", "session_checks": [], "query_executed": False, "coverage": COVERAGE, "price_basis": PRICE_BASIS,
                "flights": [], "route_date_minimum_candidates": [], "errors": [], "diagnostics": {}}
    platform = request.get("provider")
    if platform not in PLATFORMS:
        envelope["provider_status"] = "unsupported"
        envelope["errors"] = ["仅接入携程、同程"]
        return envelope
    os.chdir(root)
    sys.path.insert(0, str(root))
    from crawlers import REGISTRY
    crawler_class = REGISTRY[platform]
    origin, destination, date = request.get("origin"), request.get("destination"), request.get("date")
    if international_route(origin, destination):
        envelope["coverage"] = INTERNATIONAL_COVERAGE
        if platform=="tongcheng":
            envelope.update(status="unsupported",provider_status="unsupported",session_status="not_checked",
                            errors=["同程国际接口已返回候选，但尚未通过页面展示价校验；本轮仅采用携程已校验国际候选"])
            return envelope
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except (ValueError, TypeError):
        envelope["errors"] = ["日期无效"]
        return envelope
    if request.get("adults") != 1 or request.get("cabin") != "economy" or request.get("currency") != "CNY" or any(code not in crawler_class.CITY_NAME for code in (origin, destination)):
        envelope.update(status="unsupported", provider_status="unsupported", errors=["已有 JiPiao 入口未验证该城市、人数、舱位或币种"])
        return envelope
    if hasattr(crawler_class,"supports_route") and not crawler_class.supports_route(origin,destination):
        if not route_authorized or platform != "ctrip" or not all(code in PROBE_AIRPORTS for code in (origin, destination)):
            envelope.update(status="unsupported",provider_status="unsupported",errors=["JiPiao 尚未验证此国际航线入口，请先验证航线；未使用其他来源"])
            return envelope
    profile = root / "user_data" / platform
    if not profile.is_dir() or not (profile / "Default").is_dir():
        envelope.update(status="needs_login", provider_status="needs_login", session_status="needs_login", errors=["未找到已保存的平台登录态；未启动匿名报价"])
        return envelope
    logger = logging.getLogger("jipiao-monitor-bridge")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    logger.propagate = False
    error_types = []
    class Errors(logging.Handler):
        def emit(self, record):
            if record.levelno >= logging.ERROR:
                error_types.append(record.exc_info[0].__name__ if record.exc_info else "CrawlerError")
    logger.addHandler(Errors())
    crawler = crawler_class({"headless": True, "user_data_dir": str(root / "user_data"), "timeout_seconds": 30,
                             "delay_min": 1, "delay_max": 1, "debug": False,
                             **({"route_validation_request": {"origin": origin, "destination": destination, "date": date}} if route_authorized else {})}, logger)
    original_browser, original_collect = crawler.browser, crawler.attach_xhr_collector
    pages = []
    state = {"blocked": False}

    @contextmanager
    def authenticated_browser(self, headless=None):
        with original_browser(headless=headless) as context:
            initial = check_login(self, context)
            envelope["session_checks"].append(initial)
            envelope["session_status"] = initial["status"]
            if initial["status"] != "verified":
                raise RuntimeError("LoginNotVerified")
            envelope["query_executed"] = True
            try:
                yield context
            finally:
                for page in pages:
                    try:
                        body = page.locator("body").inner_text(timeout=5000)
                        state["blocked"] |= any(x in body for x in ("安全验证", "异常访问", "访问过于频繁", "滑块验证"))
                    except Exception as error:
                        error_types.append(type(error).__name__)
                final = check_login(self, context)
                envelope["session_checks"].append(final)
                envelope["session_status"] = final["status"]

    def collect(self, page, patterns):
        pages.append(page)
        return original_collect(page, patterns)

    crawler.browser = types.MethodType(authenticated_browser, crawler)
    crawler.attach_xhr_collector = types.MethodType(collect, crawler)
    # Share this exact lock path with every other client using these profiles.
    # Chromium's own profile lock also protects against non-cooperating clients.
    with (root / ("flight-monitor-" + platform + ".lock")).open("a") as lock:
        deadline = time.monotonic() + 40
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    envelope.update(provider_status="profile_busy", errors=["平台登录态正被其他进程使用，本次未询价"])
                    return envelope
                time.sleep(0.2)
        if not hasattr(crawler,"safe_fetch_details"):
            envelope.update(status="unsupported",provider_status="unsupported",errors=["JiPiao 尚未提供航班结构明细入口，请更新底层模块"])
            return envelope
        details = crawler.safe_fetch_details(origin, destination, [date])
    envelope["finished_at"] = stamp()
    searches=details.get("searches",[])
    http_statuses=[status for search in searches for status in search.get("http_statuses",[])]
    envelope["diagnostics"].update(error_types=sorted(set(error_types)), response_count=len(http_statuses), structure_source="jipiao", source_entry="safe_fetch_details")
    if envelope["session_status"] != "verified":
        status = "needs_login" if envelope["session_status"] == "needs_login" else "blocked" if envelope["session_status"] == "blocked" else "session_unknown"
        envelope.update(status="needs_login" if status == "needs_login" else "failed", provider_status=status,
                        errors=["已保存登录态需要重新登录；未使用匿名报价" if status == "needs_login" else "本次未能确认登录态；报价已阻止或丢弃"])
        return envelope
    if state["blocked"] or any(status in (401, 403, 429) for status in http_statuses):
        envelope.update(provider_status="blocked", errors=["平台要求验证或限制访问，本次报价未采用"])
        return envelope
    good_searches, source_errors = 0, []
    envelope["itinerary_candidates"]=[]
    envelope["rendered_cards"]=[]
    for search in searches:
        if search.get("from_city")!=origin or search.get("to_city")!=destination or search.get("depart_date")!=date:
            source_errors.append("search_request_mismatch");continue
        source_errors.extend(search.get("errors",[]))
        flights,diagnostic=extract_detail_candidates(search,request,search.get("fetched_at") or envelope["finished_at"])
        good_searches+=1
        envelope["flights"].extend(flights)
        envelope["itinerary_candidates"].extend(search.get("candidates",[]))
        envelope["rendered_cards"].extend(search.get("rendered_cards",[]))
        envelope["diagnostics"].update(diagnostic)
    envelope["diagnostics"].update(successful_responses=good_searches,source_errors=source_errors)
    # The normal return value is stored separately as a route/date candidate.
    # It is NEVER manufactured into a flight or a time-window quote.
    if good_searches:
        for record in details.get("route_date_minimum_candidates",[]):
            if record.get("platform") == platform and record.get("from_city") == origin and record.get("to_city") == destination and record.get("depart_date") == date:
                minor = price_minor(record.get("price"))
                try:
                    fetched = datetime.strptime(record["fetched_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("Asia/Shanghai"))
                    fresh = datetime.fromisoformat(envelope["queried_at"]).timestamp() - 1 <= fetched.timestamp() <= datetime.fromisoformat(envelope["finished_at"]).timestamp()
                except (ValueError, TypeError):
                    fresh = False
                if minor is not None and fresh:
                    envelope["route_date_minimum_candidates"].append({"provider": platform, "origin": origin, "destination": destination, "date": date, "price_minor": minor,
                        "currency": "CNY", "fetched_at": fetched.isoformat(), "coverage": "route_date_minimum_candidates", "price_basis": "source_default_route_date_minimum", "tax_included": None})
    if envelope["flights"]:
        # Deduplicate captures of the same candidate; keep provider identity.
        unique = {(f["flight_number"], f["departure_date"], f["departure_time"], f["price_minor"]): f for f in envelope["flights"]}
        envelope["flights"] = list(unique.values())
        unknown=envelope["diagnostics"].get("unverified_counts",{})
        partial = bool(error_types or source_errors or unknown)
        errors=[f"{REASON_LABELS.get(reason,reason)} {count} 条" for reason,count in unknown.items()]
        if source_errors:errors.append("部分接口响应未校验："+",".join(sorted(set(source_errors))))
        if error_types:errors.append("采集阶段异常："+",".join(sorted(set(error_types))))
        envelope.update(status="partial" if partial else "ok", provider_status="quote_received", errors=errors)
    elif envelope["route_date_minimum_candidates"]:
        envelope.update(status="partial", provider_status="granularity_insufficient", errors=["仅获得航线日期最低价，缺少可校验的航班／行程报价；不能用于指定时段及直飞／中转比较"])
    else:
        timeout = "TimeoutError" in error_types
        envelope.update(provider_status="timeout" if timeout else "unknown_or_failed", errors=["询价超时，未取得有效实时报价" if timeout else "JiPiao 返回空结果或无法校验；原因未确认，不代表无票"])
    return envelope


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--route-authorized", action="store_true")
    args = parser.parse_args()
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("request must be object")
        result = fetch(Path(args.root).resolve(), request, route_authorized=args.route_authorized)
    except Exception as error:
        # No exception text: browser errors can contain request/session values.
        result = {"schema_version": 1, "request": locals().get("request", {}), "status": "failed", "provider_status": "bridge_error", "session_status": "unknown",
                  "queried_at": stamp(), "finished_at": stamp(), "flights": [], "route_date_minimum_candidates": [], "errors": ["JiPiao 调用异常：" + type(error).__name__]}
    result["finished_at"] = result.get("finished_at") or stamp()
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
