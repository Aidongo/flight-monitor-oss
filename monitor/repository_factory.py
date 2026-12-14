"""Storage selection is separate from price-source selection."""
import json
from pathlib import Path

from .observation_service import ObservationService
from .repository import SQLitePriceRepository

_REPOSITORIES = {"sqlite": lambda data_dir, source_id, options: SQLitePriceRepository(data_dir / "monitor.sqlite", source_id)}


def register_repository(name, factory):
    _REPOSITORIES[name] = factory


class MonitorStore:
    def __init__(self, repository, observation_service=None):
        self.repository = repository
        self.observation_service = observation_service or ObservationService()

    def __getattr__(self, name):
        return getattr(self.repository, name)

    def record_observation(self, run_id, job, result):
        return self.observation_service.record(self.repository, run_id, job, result)


def create_store(data_dir, source_id):
    data_dir = Path(data_dir)
    path = data_dir / "storage-config.json"
    try:
        config = json.loads(path.read_text()) if path.exists() else {"backend": "sqlite"}
    except (OSError, ValueError):
        raise ValueError("存储配置无法读取")
    if not isinstance(config, dict):
        raise ValueError("存储配置应为对象")
    backend = config.get("backend", "sqlite")
    if backend not in _REPOSITORIES:
        raise ValueError("存储实现未注册：" + str(backend))
    return MonitorStore(_REPOSITORIES[backend](data_dir, source_id, config.get("options", {})))
