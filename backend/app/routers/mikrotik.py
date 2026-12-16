"""MikroTik RouterOS 7 REST API integration.

Enable it on the router:  /ip service enable www-ssl  (or www), then create a
user with the API/read/write policy. Blocking uses a forward-chain filter rule
with src-mac-address. Limits and priority use simple queues.
"""

from typing import Any

import httpx

from .base import CAPABILITY_KEYS, RouterAdapter, RouterAuthError, RouterError, UnsupportedFeature

BLOCK_COMMENT = "NetMindAI-block"
QUEUE_PREFIX = "nmai-"


class MikroTikAdapter(RouterAdapter):
    platform = "mikrotik"
    label = "MikroTik RouterOS (REST)"

    def __init__(self, cfg) -> None:
        super().__init__(cfg)
        self._http: httpx.AsyncClient | None = None

    def capabilities(self) -> dict[str, bool]:
        caps = {key: False for key in CAPABILITY_KEYS}
        caps.update(
            {
                "device_discovery": True,
                "block": True,
                "pause": True,
                "speed_limits": True,
                "priority": True,
                "wan_status": True,
                "uptime": True,
            }
        )
        return caps

    async def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                base_url=self.base_url,
                auth=(self.cfg.username, self.password),
                verify=self.cfg.verify_tls,
                timeout=12,
            )
        return self._http

    async def _request(self, method: str, path: str, json: Any = None) -> Any:
        client = await self._client()
        try:
            resp = await client.request(method, f"/rest{path}", json=json)
        except httpx.HTTPError as exc:
            raise RouterError(f"Cannot reach RouterOS REST API at {self.base_url}: {exc}") from exc
        if resp.status_code in (401, 403):
            raise RouterAuthError(f"RouterOS rejected the credentials (HTTP {resp.status_code})")
        if resp.status_code >= 400:
            raise RouterError(f"RouterOS HTTP {resp.status_code}: {resp.text[:300]}")
        if not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            return resp.text

    async def test(self) -> dict[str, Any]:
        resource = await self._request("GET", "/system/resource")
        identity = await self._request("GET", "/system/identity")
        return {
            "ok": True,
            "status": "connected",
            "message": f"Connected to {identity.get('name', 'MikroTik')} (RouterOS {resource.get('version', '')})",
            "device": f"{resource.get('board-name', '')} {resource.get('architecture-name', '')}".strip(),
            "firmware": resource.get("version", ""),
            "uptime_s": resource.get("uptime"),
            "capabilities": self.capabilities(),
        }

    async def get_status(self) -> dict[str, Any]:
        resource = await self._request("GET", "/system/resource")
        interfaces = await self._request("GET", "/interface") or []
        wan = next((i for i in interfaces if str(i.get("name", "")).lower().startswith(("ether1", "wan"))), None)
        return {
            "uptime_s": resource.get("uptime"),
            "wan_up": bool(wan and wan.get("running") in (True, "true")),
            "wan_rx_bytes": wan.get("rx-byte") if wan else None,
            "wan_tx_bytes": wan.get("tx-byte") if wan else None,
            "source": "mikrotik",
        }

    async def list_clients(self) -> list[dict[str, Any]]:
        leases = await self._request("GET", "/ip/dhcp-server/lease") or []
        clients = []
        for lease in leases:
            if lease.get("status") not in (None, "bound"):
                continue
            clients.append(
                {
                    "mac": str(lease.get("mac-address", "")).lower(),
                    "ip": lease.get("address", ""),
                    "hostname": lease.get("host-name", "") or lease.get("comment", ""),
                    "is_wireless": None,
                }
            )
        return clients

    async def _find_filter_rule(self, mac: str) -> dict[str, Any] | None:
        rules = await self._request("GET", "/ip/firewall/filter") or []
        wanted = f"{BLOCK_COMMENT}:{mac}"
        for rule in rules:
            if rule.get("comment") == wanted:
                return rule
        return None

    async def block_device(self, mac: str) -> dict[str, Any]:
        existing = await self._find_filter_rule(mac)
        if existing:
            return {"ok": True, "method": "filter rule already present", "id": existing.get(".id")}
        await self._request(
            "PUT",
            "/ip/firewall/filter",
            {
                "chain": "forward",
                "src-mac-address": mac,
                "action": "drop",
                "comment": f"{BLOCK_COMMENT}:{mac}",
            },
        )
        return {"ok": True, "method": "forward filter rule (drop)"}

    async def unblock_device(self, mac: str) -> dict[str, Any]:
        existing = await self._find_filter_rule(mac)
        if not existing:
            return {"ok": True, "message": "No block rule present"}
        await self._request("DELETE", f"/ip/firewall/filter/{existing['.id']}")
        return {"ok": True, "method": "removed forward filter rule"}

    async def _queue_for(self, mac: str) -> dict[str, Any] | None:
        queues = await self._request("GET", "/queue/simple") or []
        name = QUEUE_PREFIX + mac.replace(":", "")
        for queue in queues:
            if queue.get("name") == name:
                return queue
        return None

    async def set_limits(self, mac: str, dl_mbps: float | None, ul_mbps: float | None) -> dict[str, Any]:
        if dl_mbps is None and ul_mbps is None:
            existing = await self._queue_for(mac)
            if existing:
                await self._request("DELETE", f"/queue/simple/{existing['.id']}")
                return {"ok": True, "method": "removed simple queue"}
            return {"ok": True, "message": "No queue to remove"}
        dl = f"{dl_mbps}M" if dl_mbps else "0"
        ul = f"{ul_mbps}M" if ul_mbps else "0"
        payload = {"name": QUEUE_PREFIX + mac.replace(":", ""), "target": mac, "max-limit": f"{dl}/{ul}"}
        existing = await self._queue_for(mac)
        if existing:
            await self._request("PATCH", f"/queue/simple/{existing['.id']}", payload)
            return {"ok": True, "method": "updated simple queue", "max_limit": payload["max-limit"]}
        await self._request("PUT", "/queue/simple", payload)
        return {"ok": True, "method": "created simple queue", "max_limit": payload["max-limit"]}

    async def set_priority(self, mac: str, level: str) -> dict[str, Any]:
        priority = {"high": "1", "normal": "4", "low": "8"}.get(level, "4")
        existing = await self._queue_for(mac)
        if not existing:
            raise UnsupportedFeature(
                "priority",
                "MikroTik priority is applied inside a simple queue. Set a speed limit first.",
            )
        await self._request("PATCH", f"/queue/simple/{existing['.id']}", {"priority": f"{priority}/{priority}"})
        return {"ok": True, "method": "simple queue priority", "priority": priority}

    async def close(self) -> None:
        if self._http:
            await self._http.aclose()
