"""OpenWrt integration through the ubus JSON-RPC HTTP endpoint.

Requires: OpenWrt 21+ with uhttpd ubus access enabled and a user that may call
the session/system/uci/file objects. Blocking uses a firewall rule (uci).
Per-device shaping needs the optional helper script from agent/openwrt/.
"""

import base64
from typing import Any

import httpx

from .base import CAPABILITY_KEYS, RouterAdapter, RouterAuthError, RouterError, UnsupportedFeature

HELPER_QOS = "/usr/libexec/netmind/qos.sh"


class OpenWrtAdapter(RouterAdapter):
    platform = "openwrt"
    label = "OpenWrt (ubus)"

    def __init__(self, cfg) -> None:
        super().__init__(cfg)
        self._http: httpx.AsyncClient | None = None
        self._exec_ok: bool | None = None

    def capabilities(self) -> dict[str, bool]:
        caps = {key: False for key in CAPABILITY_KEYS}
        caps.update(
            {
                "device_discovery": True,
                "block": True,
                "pause": True,
                "wan_status": True,
                "ssid": True,
                "uptime": True,
                "speed_limits": True,  # through the helper script when installed
                "priority": True,
            }
        )
        return caps

    async def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                base_url=self.base_url,
                verify=self.cfg.verify_tls,
                timeout=10,
                auth=(self.cfg.username, self.password) if self.cfg.username and not self.session else None,
            )
        return self._http

    async def _rpc(self, method: str, params: list[Any]) -> Any:
        client = await self._client()
        try:
            resp = await client.post(
                "/ubus",
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            )
        except httpx.HTTPError as exc:
            raise RouterError(f"Cannot reach ubus on {self.base_url}: {exc}") from exc
        if resp.status_code == 401:
            raise RouterAuthError("ubus rejected the credentials (HTTP 401)")
        if resp.status_code >= 400:
            raise RouterError(f"ubus HTTP {resp.status_code}: {resp.text[:200]}")
        body = resp.json()
        if "error" in body:
            raise RouterError(f"ubus error: {body['error']}")
        return body.get("result")

    async def login(self) -> None:
        if self.session:
            return
        try:
            result = await self._rpc(
                "call",
                [
                    "00000000000000000000000000000000",
                    "session",
                    "login",
                    {"username": self.cfg.username, "password": self.password},
                ],
            )
        except RouterError:
            raise
        if not result or result[0] != 0 or not result[1].get("ubus_rpc_session"):
            raise RouterAuthError(result[1].get("message", "Login failed") if result else "Login failed")
        self.session = result[1]["ubus_rpc_session"]
        client = await self._client()
        client.auth = None  # type: ignore[assignment]

    async def call(self, obj: str, method: str, params: dict[str, Any] | None = None) -> Any:
        await self.login()
        result = await self._rpc("call", [self.session, obj, method, params or {}])
        if not result:
            raise RouterError("Empty ubus response")
        if result[0] != 0:
            message = result[1].get("message") if len(result) > 1 and isinstance(result[1], dict) else f"code {result[0]}"
            raise RouterError(f"{obj}.{method}: {message}")
        return result[1]

    async def exec(self, command: str, *args: str) -> dict[str, Any]:
        try:
            return await self.call("file", "exec", {"command": command, "params": list(args)})
        except RouterError as exc:
            self._exec_ok = False
            raise UnsupportedFeature(
                "router_command",
                f"The router refused '{command}' ({exc}). Enable rpcd file exec or install the helper script.",
            ) from exc

    async def test(self) -> dict[str, Any]:
        board = await self.call("system", "board")
        info = await self.call("system", "info")
        network = await self.call("network.interface.wan", "status")
        try:
            await self.exec("true")
            self._exec_ok = True
        except UnsupportedFeature:
            self._exec_ok = False
        try:
            await self.call("file", "read", {"path": HELPER_QOS})
            helper = True
        except RouterError:
            helper = False
        caps = self.capabilities()
        caps["speed_limits"] = bool(self._exec_ok and helper)
        caps["priority"] = bool(self._exec_ok and helper)
        return {
            "ok": True,
            "status": "connected",
            "message": f"Connected to {board.get('model', 'OpenWrt')} ({info.get('release', {}).get('description', '')})",
            "device": board.get("model", ""),
            "firmware": info.get("release", {}).get("description", ""),
            "uptime_s": info.get("uptime"),
            "wan_up": bool(network.get("up")),
            "capabilities": caps,
            "helper_installed": helper,
            "exec_allowed": bool(self._exec_ok),
        }

    async def get_status(self) -> dict[str, Any]:
        info = await self.call("system", "info")
        ssid = ""
        try:
            wireless = await self.call("network.wireless", "status")
        except RouterError:
            wireless = {}
        for radio in (wireless or {}).values():
            for iface in radio.get("interfaces", []):
                if iface.get("config", {}).get("disabled") is not True:
                    ssid = iface.get("config", {}).get("ssid") or ssid
        return {"uptime_s": info.get("uptime"), "ssid": ssid, "source": "openwrt"}

    async def _leases(self) -> list[dict[str, Any]]:
        try:
            data = await self.call("file", "read", {"path": "/tmp/dhcp.leases"})
        except RouterError:
            return []
        raw = data.get("data", "")
        try:
            text = base64.b64decode(raw).decode(errors="replace")
        except Exception:
            text = raw
        clients = []
        for line in text.splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            _, mac, ip, host = parts[:4]
            clients.append(
                {
                    "mac": mac.lower(),
                    "ip": ip,
                    "hostname": "" if host == "*" else host,
                    "is_wireless": None,
                }
            )
        return clients

    async def _wireless_map(self) -> dict[str, bool]:
        """Map MAC -> True for clients seen by hostapd."""
        found: dict[str, bool] = {}
        try:
            wireless = await self.call("network.wireless", "status")
        except RouterError:
            return found
        for radio in (wireless or {}).values():
            for iface in radio.get("interfaces", []):
                name = iface.get("ifname")
                if not name:
                    continue
                try:
                    data = await self.call(f"hostapd.{name}", "get_clients", {})
                except RouterError:
                    continue
                for mac in (data.get("clients") or {}):
                    found[mac.lower()] = True
        return found

    async def list_clients(self) -> list[dict[str, Any]]:
        clients = await self._leases()
        wireless = await self._wireless_map()
        for client in clients:
            client["is_wireless"] = wireless.get(client["mac"])
        for mac in wireless:
            if not any(c["mac"] == mac for c in clients):
                clients.append({"mac": mac, "ip": "", "hostname": "", "is_wireless": True})
        return clients

    async def block_device(self, mac: str) -> dict[str, Any]:
        name = "nmai_block_" + mac.replace(":", "")
        await self.call(
            "uci",
            "set",
            {
                "config": "firewall",
                "type": "rule",
                "name": name,
                "values": {
                    "name": name,
                    "src_mac": mac,
                    "dest": "wan",
                    "proto": "all",
                    "target": "DROP",
                    "enabled": "1",
                },
            },
        )
        await self.call("uci", "commit", {"config": "firewall"})
        await self.exec("/sbin/reload_config")
        return {"ok": True, "method": "uci firewall DROP rule", "rule": name}

    async def unblock_device(self, mac: str) -> dict[str, Any]:
        name = "nmai_block_" + mac.replace(":", "")
        try:
            await self.call("uci", "delete", {"config": "firewall", "type": "rule", "name": name})
        except RouterError:
            return {"ok": True, "message": "No firewall rule found for this device"}
        await self.call("uci", "commit", {"config": "firewall"})
        await self.exec("/sbin/reload_config")
        return {"ok": True, "method": "removed firewall rule", "rule": name}

    async def set_limits(self, mac: str, dl_mbps: float | None, ul_mbps: float | None) -> dict[str, Any]:
        await self.call("file", "read", {"path": HELPER_QOS})
        ip = ""
        for client in await self._leases():
            if client["mac"] == mac:
                ip = client["ip"]
        if not ip:
            raise UnsupportedFeature("speed_limits", "Device has no DHCP lease, so the shaper cannot target it")
        args = ["set", mac, ip, str(dl_mbps or 0), str(ul_mbps or 0)]
        result = await self.exec(HELPER_QOS, *args)
        return {"ok": True, "method": "NetMind QoS helper (tc/HTB)", "output": result}

    async def set_priority(self, mac: str, level: str) -> dict[str, Any]:
        await self.call("file", "read", {"path": HELPER_QOS})
        ip = ""
        for client in await self._leases():
            if client["mac"] == mac:
                ip = client["ip"]
        if not ip:
            raise UnsupportedFeature("priority", "Device has no DHCP lease")
        result = await self.exec(HELPER_QOS, "priority", mac, ip, level)
        return {"ok": True, "method": "NetMind QoS helper", "output": result}

    async def close(self) -> None:
        if self._http:
            await self._http.aclose()
