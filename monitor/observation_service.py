"""Price decisions without SQL, browser dependencies, or source-specific parsing."""
from dataclasses import dataclass

from .model import canonical


@dataclass
class Observation:
    status: str
    quotes: list
    selected: dict | None
    coverage: str
    error: str
    metadata: dict
    raw: str


def price_scope(quote):
    return tuple(quote.get(k) for k in ("currency", "price_basis", "tax_included", "adults", "cabin"))


class ObservationService:
    def prepare(self, result):
        quotes = result.get("flights", [])
        valid = [q for q in quotes if isinstance(q, dict) and type(q.get("price_minor")) is int and q["price_minor"] > 0] if result.get("status") in ("ok", "partial") else []
        valid.sort(key=lambda q: (q["price_minor"], q.get("departure_time", ""), q.get("flight_number", "")))
        metadata = result.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {k: result[k] for k in ("provider_routing", "route_date_minimum_candidates") if k in result}
            if "provider_status" in result:
                metadata["providers"] = result["provider_status"]
            if not metadata:
                import json
                try:
                    value = json.loads(result.get("raw") or "{}")
                    metadata = value if isinstance(value, dict) else {}
                except (ValueError, TypeError):
                    metadata = {}
        return Observation(result.get("status", "failed"), valid, valid[0] if valid else None,
                           result.get("coverage", "recommendations"), str(result.get("error") or "")[:1000],
                           metadata, str(result.get("raw") or "")[:64000])

    @staticmethod
    def decide(previous, job, quote, timestamp):
        if quote is None:
            return {"update_best": False, "event": None}
        if previous is not None and price_scope(previous["quote"]) != price_scope(quote):
            return {"update_best": False, "event": None, "error": "报价的税费、人数或价格口径发生变化，未与原基线混合；需要建立新的比较配置"}
        price = quote["price_minor"]
        if previous is not None and price >= previous["price_minor"]:
            return {"update_best": False, "event": None}
        event = None if previous is None else {"job": job, "previous_price_minor": previous["price_minor"],
                 "price_minor": price, "quote": quote, "observed_at": timestamp}
        return {"update_best": True, "event": event}

    def record(self, repository, run_id, job, result):
        return repository.commit_observation(run_id, job, self.prepare(result), self.decide)
