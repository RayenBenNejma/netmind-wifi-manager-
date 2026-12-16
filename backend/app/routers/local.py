"""Local agent adapter: monitors from the machine that runs NetMind AI.

It can discover devices on the LAN (ARP + ICMP) and measure this host's traffic
and latency, but it cannot control other devices because a plain Realtek-style
router web UI exposes no management API. All control capabilities are off.
"""

from typing import Any

from .base import CAPABILITY_KEYS, RouterAdapter


class LocalAgentAdapter(RouterAdapter):
    platform = "local"
    label = "Local network agent (no router API)"

    def capabilities(self) -> dict[str, bool]:
        caps = {key: False for key in CAPABILITY_KEYS}
        caps.update({"wan_status": True, "ssid": True, "uptime": True})
        return caps

    async def test(self) -> dict[str, Any]:
        return {
            "ok": True,
            "status": "limited",
            "message": (
                "Local agent is active. It discovers LAN devices and measures this "
                "computer's traffic. Router-side control needs OpenWrt, MikroTik, "
                "UniFi, or the optional router helper agent."
            ),
            "capabilities": self.capabilities(),
        }
