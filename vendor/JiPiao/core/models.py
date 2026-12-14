"""数据模型"""
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional


@dataclass
class FlightPrice:
    platform: str           # ctrip / fliggy / tongcheng / qunar
    from_city: str          # 出发地（三字码）
    to_city: str            # 目的地（三字码）
    depart_date: str        # YYYY-MM-DD
    price: float            # 最低价（含税或裸价，视平台展示）
    airline: str = ""       # 航司
    flight_no: str = ""     # 航班号
    depart_time: str = ""   # HH:MM
    arrive_time: str = ""   # HH:MM
    fetched_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    extra: str = ""         # 备用字段（JSON 字符串等）
    data_grain: str = "route_date_minimum"  # 默认最低价不能冒充航班明细
    itinerary_type: str = "unknown"       # nonstop / stopover / connecting / unknown
    transfer_count: Optional[int] = None  # 换机次数；未知必须为 None
    stopover_count: Optional[int] = None  # 同一航段的经停次数
    is_direct: Optional[bool] = None      # 无换机且无经停才为 True
    segments: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FlightCandidate:
    """航班结构与政策候选；policy price 不是已核验完整行程成交价。"""
    platform: str
    from_city: Optional[str]
    to_city: Optional[str]
    depart_date: Optional[str]
    departure: Optional[str]
    arrival: Optional[str]
    flight_no: Optional[str]
    airline: Optional[str]
    itinerary_type: str = "unknown"
    transfer_count: Optional[int] = None
    stopover_count: Optional[int] = None
    is_direct: Optional[bool] = None
    segments: list = field(default_factory=list)
    policies: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    missing_fields: list = field(default_factory=list)
    data_grain: str = "flight_candidate"

    def to_dict(self):
        return asdict(self)


@dataclass
class FlightSearchDetails:
    platform: str
    from_city: str
    to_city: str
    depart_date: str
    candidates: list = field(default_factory=list)
    rendered_cards: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    http_statuses: list = field(default_factory=list)
    status: str = "unknown_or_failed"
    session_status: str = "unknown"  # 调用方必须执行登录门禁，不能默认已登录
    coverage: str = "flight_structure_candidates"
    fetched_at: str = field(default_factory=lambda: datetime.now().astimezone().isoformat())

    def to_dict(self):
        return asdict(self)


@dataclass
class Route:
    from_code: str
    from_name: str
    to_code: str
    to_name: str
    dates: list
    alert_threshold: float = 0
