"""携程机票：m.ctrip.com H5 (taro) + 手机UA + XHR 拦截

数据源接口 flightListSearchForH5 返回 JSON。
每个航班(fltitem)的 policyinfo 内含多个销售政策，
每个政策有 tprice(含税价) 与 quantity(余票)。quantity 为 null/0 表示
无票(诱饵价)，必须剔除，否则会拿到买不到的超低价。
"""
import os
import re
import json
import urllib.parse
from typing import List

from core.models import FlightPrice
from core.international_flights import AIRPORT_TIMEZONES, INTERNATIONAL_AIRPORT_NAMES, INTERNATIONAL_ROUTES, international_route, supported_route
from .base import BaseCrawler


class CtripCrawler(BaseCrawler):
    name = "ctrip"
    use_mobile = True  # 移动端 H5

    # 携程 H5 机票单程列表（taro 版，用户提供的真实入口）
    URL_TPL = ("https://m.ctrip.com/html5/flight/taro/first?from=inner"
               "&tripType=ONE_WAY"
               "&dcity={from_city}&dcityName={from_name}"
               "&acity={to_city}&acityName={to_name}"
               "&ddate={date}")

    # 仅认航班列表接口；LowestPriceSearch 是跨日期低价日历，会混入其他日期价格
    XHR_KEYS = [
        "flightListSearchForH5",
    ]
    INTERNATIONAL_XHR_KEYS = ["/14780/listSearchForH5", "/14780/listSearchNextForH5"]

    CITY_NAME = {
        "SZX": "深圳", "KMG": "昆明", "PEK": "北京", "BJS": "北京",
        "SHA": "上海", "PVG": "上海", "CAN": "广州", "HGH": "杭州",
        "CTU": "成都", "SIA": "西安", "CKG": "重庆", "NKG": "南京",
        "WUH": "武汉", "CSX": "长沙", "XMN": "厦门", "SYX": "三亚",
        "HAK": "海口", "LJG": "丽江", "DLU": "大理", "JHG": "西双版纳",
        "DIG": "香格里拉", "TCZ": "腾冲", "FOC": "福州", "SIN": "新加坡",
    }
    CITY_NAME.update(INTERNATIONAL_AIRPORT_NAMES)

    @classmethod
    def supports_route(cls, origin, destination):
        return supported_route(origin, destination, cls.CITY_NAME)

    def supports_query(self, origin, destination, date=None):
        if self.supports_route(origin, destination):
            return True
        permission = self.config.get("route_validation_request") or {}
        return (permission.get("origin"), permission.get("destination")) == (origin, destination) and (date is None or permission.get("date") == date) and origin != destination and all(c in self.CITY_NAME and c in AIRPORT_TIMEZONES for c in (origin, destination))

    def search_url(self, origin, destination, date):
        if not self.supports_query(origin, destination, date):
            raise ValueError("international_route_not_verified")
        if international_route(origin, destination):
            query = {"tripType":"ONE_WAY", "dcity":origin, "dcityName":self.CITY_NAME[origin],
                     "acity":destination, "acityName":self.CITY_NAME[destination], "ddate":date,
                     "regionType":"INTERNATIONAL", "adult":1, "child":0, "baby":0, "cabin":"ECONOMY", "seat":0}
            if (origin, destination) in INTERNATIONAL_ROUTES:
                query.update(disic=2 if origin == "SIN" else 1, aisic=2 if destination == "SIN" else 1)
            # A new airport pair is resolved by the actual H5 page. Do not guess
            # country flags from the Singapore special case. The response must
            # still match these exact airport codes and date before acceptance.
            return "https://m.ctrip.com/html5/flight/taro/interFirst?" + urllib.parse.urlencode(query)
        return self.URL_TPL.format(from_city=origin, to_city=destination,
                                   from_name=urllib.parse.quote(self.CITY_NAME[origin]), to_name=urllib.parse.quote(self.CITY_NAME[destination]), date=date)

    def login_url(self) -> str:
        return (
            "https://accounts.ctrip.com/h5login/"
            "?from=https%3A%2F%2Fm.ctrip.com%2Fwebapp%2Fmyctrip%2F"
            "&backurl=https%3A%2F%2Fm.ctrip.com%2Fwebapp%2Fmyctrip"
        )

    def fetch(self, from_city: str, to_city: str, dates: List[str]) -> List[FlightPrice]:
        results: List[FlightPrice] = []
        with self.browser() as ctx:
            page = self.new_page(ctx)
            for date in dates:
                fc, tc = from_city.upper(), to_city.upper()
                international = international_route(fc, tc)
                url = self.search_url(fc, tc, date)
                self.logger.info("[ctrip] GET %s", url)
                captured = self.attach_xhr_collector(page, self.INTERNATIONAL_XHR_KEYS if international else self.XHR_KEYS)
                try:
                    page.goto(url, wait_until="domcontentloaded")
                    page.wait_for_timeout(15000 if international else 8000)
                    if self._collect_flight_details or international:
                        from core.page_cards import collect_cards
                        cards = collect_cards(page, self.name, international=international)
                        self._save_flight_details(captured, from_city, to_city, date, cards)
                    else:
                        for _ in range(4):
                            try:
                                page.mouse.wheel(0, 2000)
                            except Exception:
                                pass
                            page.wait_for_timeout(1200)

                    if international:
                        rendered = {card.get("price_minor") for card in cards}
                        policies = [p for c in self._flight_details[-1]["candidates"] for p in c.get("policies", [])]
                        prices = [p["price"] for p in policies if p.get("available") is True and p.get("cabin")=="economy" and p.get("currency")=="CNY" and p.get("price") is not None and int(round(p["price"]*100)) in rendered]
                        price = min(prices) if prices else None
                    else:
                        price = self._pick_lowest(captured)
                    self._dump_xhr(captured, f"ctrip_xhr_{date}")
                    if price is not None:
                        results.append(FlightPrice(
                            platform=self.name,
                            from_city=from_city, to_city=to_city,
                            depart_date=date, price=price,
                        ))
                        self.logger.info("[ctrip] %s 最低价 ¥%.0f", date, price)
                    else:
                        self.logger.warning("[ctrip] %s 未解析到价格", date)
                        self._debug_snapshot(page, f"nopx_{date}")
                except Exception as e:
                    self.logger.exception("[ctrip] %s 抓取异常: %s", date, e)
                self._sleep()
        return results

    def _pick_lowest(self, captured: list) -> float | None:
        prices: list = []
        for item in captured:
            prices.extend(self._extract_ctrip_prices(item.get("text", "")))
        prices = [p for p in prices if 100 <= p <= 50000]
        return float(min(prices)) if prices else None

    @staticmethod
    def _extract_ctrip_prices(text: str) -> list:
        """解析携程 flightListSearchForH5 JSON，返回所有"有票"政策的含税价。

        逐航班递归遍历 policyinfo，配对 (tprice, quantity)，
        quantity 为 null/0 的政策剔除（无票诱饵价）。
        """
        if not text:
            return []
        try:
            obj = json.loads(text)
        except Exception:
            # 解析失败则退回正则（但仍要求 tprice 与 quantity 在同一对象，尽量配对）
            return CtripCrawler._regex_fallback(text)

        flts = obj.get("fltitem")
        if not isinstance(flts, list):
            return CtripCrawler._regex_fallback(text)

        prices: list = []

        def scan(node):
            """递归找 tprice，并取同级 quantity 判断是否有票"""
            if isinstance(node, dict):
                if "tprice" in node:
                    tp = node.get("tprice")
                    qty = node.get("quantity", None)
                    try:
                        tpv = int(float(tp))
                    except Exception:
                        tpv = None
                    has_ticket = qty is not None
                    if has_ticket:
                        try:
                            has_ticket = int(qty) > 0
                        except Exception:
                            has_ticket = True  # 非数字但非 null，视为有票
                    if tpv is not None and has_ticket:
                        prices.append(tpv)
                for v in node.values():
                    scan(v)
            elif isinstance(node, list):
                for v in node:
                    scan(v)

        for f in flts:
            scan(f)
        return prices

    @staticmethod
    def _regex_fallback(text: str) -> list:
        """JSON 解析失败时的兜底：仅取 tprice 紧跟 quantity 非 null 的。"""
        prices: list = []
        for m in re.finditer(
            r'"tprice"\s*:\s*(\d+(?:\.\d+)?)\s*,\s*"quantity"\s*:\s*(null|"?\d+"?)',
            text,
        ):
            qty = m.group(2)
            if qty == "null":
                continue
            try:
                if int(qty.strip('"')) <= 0:
                    continue
            except Exception:
                pass
            prices.append(int(float(m.group(1))))
        return prices

    def _dump_xhr(self, captured: list, tag: str):
        if not self.debug or not captured:
            return
        os.makedirs(self.debug_dir, exist_ok=True)
        path = os.path.join(self.debug_dir, tag + ".txt")
        try:
            with open(path, "w", encoding="utf-8") as f:
                for i, item in enumerate(captured):
                    f.write(f"\n----- [{i}] {item['url']} -----\n")
                    f.write((item.get("text") or "")[:200000])
                    f.write("\n")
            self.logger.info("[ctrip] 已保存 XHR: %s", path)
        except Exception:
            pass
