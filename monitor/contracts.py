"""Public quote contract. Adapters own source parsing; the monitor owns comparison."""
from typing import Callable, Optional, Protocol, TypedDict


class QuoteRequest(TypedDict):
    provider: str
    origin: str
    destination: str
    date: str
    adults: int
    cabin: str
    currency: str


class FlightQuote(TypedDict, total=False):
    data_grain: str
    source: str
    provider: str
    provider_label: str
    price_minor: int
    currency: str
    price_basis: str
    tax_included: Optional[bool]
    adults: int
    cabin: str
    fetched_at: str
    departure_date: str
    departure_time: str
    departure_timezone: str
    arrival_date: str
    arrival_time: str
    arrival_timezone: str
    origin_airport: str
    destination_airport: str
    flight_number: str
    stops: int
    segments: list


class QuoteBatch(TypedDict, total=False):
    schema_version: int
    request: QuoteRequest
    status: str
    provider_status: str
    session_status: str
    data_grain: str
    queried_at: str
    finished_at: str
    flights: list[FlightQuote]
    route_date_minimum_candidates: list
    errors: list[str]
    diagnostics: dict


class QuoteAdapter(Protocol):
    adapter_id: str
    label: str

    def capabilities(self) -> dict: ...
    def check_runtime(self) -> None: ...
    def health(self) -> dict: ...
    def fetch(self, request: QuoteRequest, cancelled: Optional[Callable] = None) -> QuoteBatch: ...


class TripConflict(ValueError):
    """A lifecycle mutation conflicts with a running trip or notification."""


LEGACY_LABELS = {
    "jipiao": "JiPiao", "jipiao_ctrip": "携程", "jipiao_tongcheng": "同程",
    "ctrip": "携程", "tongcheng": "同程", "google_flights": "Google Flights",
    "google_flights_rpc": "Google Flights", "google_flights_page": "Google Flights",
}


def source_label(quote):
    """Historical source names live at the compatibility boundary, not in the UI."""
    return quote.get("provider_label") or quote.get("source_label") or LEGACY_LABELS.get(
        quote.get("provider"), LEGACY_LABELS.get(quote.get("source"), quote.get("source") or "历史来源"))


def price_description(quote):
    basis = quote.get("price_basis")
    tax = quote.get("tax_included")
    if basis == "single_adult_list_price":
        return "1 位成人含税候选价" if tax is True else "1 位成人候选价，税费未确认" if tax is None else "1 位成人候选价，未含税"
    if basis == "per_adult":
        return "每位成人平台价"
    return quote.get("price_basis_label") or "平台候选价"
