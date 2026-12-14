"""Compatibility facade: storage is injected into the source-neutral observation service."""
from .observation_service import ObservationService
from .repository import SQLitePriceRepository


class Store(SQLitePriceRepository):
    def __init__(self, path, data_source="jipiao", observation_service=None):
        super().__init__(path, data_source)
        self.observation_service = observation_service or ObservationService()

    def record_observation(self, run_id, job, result):
        return self.observation_service.record(self, run_id, job, result)
