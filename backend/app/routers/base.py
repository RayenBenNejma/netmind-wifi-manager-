"""Shared interface for router integrations.

Each adapter reports honest capabilities. A feature that the router cannot do
raises ``UnsupportedFeature`` so the UI never shows a working button for it.
"""

from typing import Any

from ..models import RouterConfig
from ..security import decrypt

CAPABILITY_KEYS = [
    "device_discovery",
    "per_device_traffic",
    "block",
    "pause",
    "speed_limits",
    "priority",
    "wan_status",
    "ssid",
    "uptime",
]


class RouterError(Exception):
    pass


class RouterAuthError(RouterError):
    pass


class UnsupportedFeature(RouterError):
    def __init__(self, feature: str, detail: str = "") -> None:
        self.feature = feature
        self.detail = detail
        super().__init__(detail or f"{feature} is not supported by this router")


class RouterAdapter:
    platform = "base"
    label = "Base"

    def __init__(self, cfg: RouterConfig) -> None:
        self.cfg = cfg
        self.password = decrypt(cfg.password_enc)
        self.token = decrypt(cfg.api_token_enc)
        self.session: str | None = None

    # --- helpers ---------------------------------------------------------
    @property
    def scheme(self) -> str:
        return "https" if self.cfg.use_tls else "http"

    @property
    def base_url(self) -> str:
        host = self.cfg.host.strip() or "192.168.1.1"
        default_port = 443 if self.cfg.use_tls else 80
        if self.cfg.port and self.cfg.port != default_port:
            return f"{self.scheme}://{host}:{self.cfg.port}"
        return f"{self.scheme}://{host}"

    @classmethod
    def default_capabilities(cls) -> dict[str, bool]:
        return {key: False for key in CAPABILITY_KEYS}

    def capabilities(self) -> dict[str, bool]:
        return self.default_capabilities()

    # --- contract --------------------------------------------------------
    async def test(self) -> dict[str, Any]:
        """Connect, verify credentials, return status + capabilities."""
        raise NotImplementedError

    async def get_status(self) -> dict[str, Any]:
        return {}

    async def list_clients(self) -> list[dict[str, Any]]:
        return []

    async def block_device(self, mac: str) -> dict[str, Any]:
        raise UnsupportedFeature("block", f"{self.label} integration does not support blocking in this build")

    async def unblock_device(self, mac: str) -> dict[str, Any]:
        raise UnsupportedFeature("block", f"{self.label} integration does not support blocking in this build")

    async def set_limits(self, mac: str, dl_mbps: float | None, ul_mbps: float | None) -> dict[str, Any]:
        raise UnsupportedFeature("speed_limits", f"{self.label} integration does not support per-device limits")

    async def set_priority(self, mac: str, level: str) -> dict[str, Any]:
        raise UnsupportedFeature("priority", f"{self.label} integration does not support priority")

    async def close(self) -> None:
        return None

    def describe(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "label": self.label,
            "host": self.cfg.host,
            "port": self.cfg.port,
            "capabilities": self.capabilities(),
        }
