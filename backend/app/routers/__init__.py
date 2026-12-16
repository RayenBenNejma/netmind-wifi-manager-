import json
import time
from typing import Any

from ..models import RouterConfig
from .base import RouterAdapter, RouterAuthError, RouterError, UnsupportedFeature
from .local import LocalAgentAdapter
from .mikrotik import MikroTikAdapter
from .openwrt import OpenWrtAdapter
from .unifi import UniFiAdapter

PLATFORMS = {
    "local": LocalAgentAdapter,
    "openwrt": OpenWrtAdapter,
    "mikrotik": MikroTikAdapter,
    "unifi": UniFiAdapter,
}

_cache: dict[str, Any] = {"key": None, "adapter": None, "ts": 0}


def build_adapter(cfg: RouterConfig) -> RouterAdapter:
    cls = PLATFORMS.get(cfg.platform, LocalAgentAdapter)
    return cls(cfg)


def current_adapter(cfg: RouterConfig) -> RouterAdapter:
    key = (cfg.platform, cfg.host, cfg.port, cfg.username, cfg.password_enc, cfg.api_token_enc, cfg.use_tls, cfg.site, cfg.enabled)
    if _cache["key"] != key:
        _cache["adapter"] = build_adapter(cfg)
        _cache["key"] = key
        _cache["ts"] = time.time()
    return _cache["adapter"]


def active_adapter(cfg: RouterConfig) -> RouterAdapter:
    """The adapter actually used. Falls back to the local agent when the router
    is disabled or not configured."""
    if not cfg.enabled or cfg.platform == "local":
        return LocalAgentAdapter(cfg)
    return current_adapter(cfg)


def capabilities_of(cfg: RouterConfig) -> dict[str, bool]:
    try:
        return json.loads(cfg.capabilities or "{}") or active_adapter(cfg).capabilities()
    except (ValueError, TypeError):
        return active_adapter(cfg).capabilities()


__all__ = [
    "RouterAdapter",
    "RouterAuthError",
    "RouterError",
    "UnsupportedFeature",
    "PLATFORMS",
    "build_adapter",
    "current_adapter",
    "active_adapter",
    "capabilities_of",
]
