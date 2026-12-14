"""Adapter registration and runtime wiring. Adding a source does not change storage."""
import json
import re
from pathlib import Path

from .quote_service import QuoteService

_FACTORIES = {}


def register_adapter(adapter_id, factory):
    if not re.fullmatch(r"[a-z][a-z0-9_:-]{0,63}", adapter_id):
        raise ValueError("报价适配器名称无效")
    _FACTORIES[adapter_id] = factory


def _jipiao(data_dir, options):
    from .jipiao_provider import JiPiaoProvider
    return JiPiaoProvider(data_dir, root=options.get("root"))


register_adapter("jipiao", _jipiao)


def create_quote_service(data_dir):
    path = Path(data_dir) / "provider-config.json"
    if path.exists():
        try:
            config = json.loads(path.read_text())
        except (OSError, ValueError):
            raise ValueError("报价渠道配置无法读取")
        if not isinstance(config, dict):
            raise ValueError("报价渠道配置应为对象")
    else:
        config = {"adapter": "jipiao"}
    name = config.get("adapter", "jipiao")
    if name not in _FACTORIES:
        raise ValueError("报价适配器未注册：" + str(name))
    options = config.get("options", {})
    if not isinstance(options, dict):
        raise ValueError("报价适配器选项应为对象")
    adapter = _FACTORIES[name](Path(data_dir), options)
    selection = {"backup": config["backup"]} if "backup" in config else {}
    return QuoteService(adapter, config.get("primary"), source_id=config.get("comparison_namespace"), **selection)


def registered_adapters():
    return sorted(_FACTORIES)
