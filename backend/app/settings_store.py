import json
from typing import Any

from .db import SessionLocal
from .models import Setting

DEFAULTS: dict[str, Any] = {
    "management_mode": "manual",  # manual | assist
    "alert_new_device": True,
    "alert_bandwidth_threshold_mbps": 0,  # 0 = disabled
    "alert_router_offline": True,
    "notify_paused": True,
    "theme": "dark",
    "monitoring_interval": 2,
    "discovery_interval": 60,
    "ai_provider": "none",  # none | openai | anthropic | ollama
    "ai_base_url": "https://api.openai.com/v1",
    "ai_model": "gpt-4o-mini",
    "ai_api_key_enc": "",
    "ai_temperature": 0.2,
    "speed_test_auto": False,
    "agent_hostname": "",
    "allow_ai_auto_apply": False,
}


def get_all() -> dict[str, Any]:
    data = dict(DEFAULTS)
    with SessionLocal() as s:
        for row in s.query(Setting).all():
            try:
                data[row.key] = json.loads(row.value)
            except json.JSONDecodeError:
                data[row.key] = row.value
    return data


def get(key: str, default: Any = None) -> Any:
    return get_all().get(key, DEFAULTS.get(key, default))


def set_many(values: dict[str, Any]) -> None:
    with SessionLocal() as s:
        for key, value in values.items():
            row = s.get(Setting, key)
            payload = json.dumps(value)
            if row:
                row.value = payload
            else:
                s.add(Setting(key=key, value=payload))
        s.commit()


def public_settings() -> dict[str, Any]:
    data = get_all()
    data["ai_api_key_set"] = bool(data.pop("ai_api_key_enc", ""))
    return data
