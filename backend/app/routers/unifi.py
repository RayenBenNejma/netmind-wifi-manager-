"""UniFi Network integration (local controller with an API key).

Create a local admin + API key in the UniFi OS console and paste the key here.
Blocking uses stamgr block-sta. Limits use a per-client bandwidth profile
(usergroup) with down/up rates in kbps.
"""

from typing import Any

import httpx

from .base import CAPABILITY_KEYS, RouterAdapter, RouterAuthError, RouterError

PROFILE_NAME = "NetMindAI limits"


class UniFiAdapter(RouterAdapter):
    platform = "unifi"
    label = "UniFi Network (controller API)"

    def __init__(self, cfg) -> None:
        super().__init__(cfg)
        self._http: httpx.AsyncClient | None = None
        self._prefix = "/proxy/network/api"

    def capabilities(self) -> dict[str, bool]:
        caps = {key: False for key in CAPABILITY_KEYS}
        caps.update(
            {
                "device_discovery": True,
                "block": True,
                "pause": True,
                "speed_limits": True,
                "wan_status": True,
                "ssid": True,
                "uptime": True,
            }
        )
        return caps

    async def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            headers = {"X-API-KEY": self.token, "Accept": "application/json"} if self.token else {}
            self._http = httpx.AsyncClient(
                base_url=self.base_url,
                headers=headers,
                auth=(self.cfg.username, self.password) if self.password else None,
                verify=self.cfg.verify_tls,
                timeout=15,
            )
        return self._http

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        client = await self._client()
        try:
            resp = await client.get(f"{self._prefix}{path}", params=params)
        except httpx.HTTPError as exc:
            raise RouterError(f"Cannot reach the UniFi controller: {exc}") from exc
        if resp.status_code == 401:
            if self._prefix == "/proxy/network/api":
                self._prefix = "/api"  # self-hosted controller without UniFi OS
                return await self._get(path, params)
            raise RouterAuthError("UniFi controller rejected the API key")
        if resp.status_code >= 400:
            raise RouterError(f"UniFi HTTP {resp.status_code}: {resp.text[:200]}")
        body = resp.json()
        if body.get("meta", {}).get("rc") == "error":
            raise RouterError(body["meta"].get("msg", "UniFi API error"))
        return body.get("data")

    async def _cmd(self, payload: dict[str, Any]) -> Any:
        client = await self._client()
        resp = await client.post(f"{self._prefix}/s/{self.cfg.site or 'default'}/cmd/stamgr", json=payload)
        if resp.status_code >= 400:
            raise RouterError(f"UniFi command failed ({resp.status_code}): {resp.text[:200]}")
        return resp.json().get("data")

    async def test(self) -> dict[str, Any]:
        devices = await self._get(f"/s/{self.cfg.site or 'default'}/stat/device") or []
        if not devices:
            raise RouterError("Controller answered but returned no UniFi devices")
        gw = next((d for d in devices if d.get("type") == "ugw" or d.get("type") == "udm"), devices[0])
        return {
            "ok": True,
            "status": "connected",
            "message": f"Connected to UniFi controller ({len(devices)} adopted devices)",
            "device": gw.get("model", ""),
            "firmware": gw.get("version", ""),
            "uptime_s": gw.get("uptime"),
            "capabilities": self.capabilities(),
        }

    async def get_status(self) -> dict[str, Any]:
        devices = await self._get(f"/s/{self.cfg.site or 'default'}/stat/device") or []
        gw = next((d for d in devices if d.get("type") == "ugw"), devices[0] if devices else {})
        ssid = ""
        try:
            wlans = await self._get(f"/s/{self.cfg.site or 'default'}/rest/wlanconf") or []
            ssid = wlans[0].get("name", "") if wlans else ""
        except RouterError:
            pass
        return {"uptime_s": gw.get("uptime"), "ssid": ssid, "source": "unifi"}

    async def list_clients(self) -> list[dict[str, Any]]:
        clients = await self._get(f"/s/{self.cfg.site or 'default'}/stat/sta") or []
        result = []
        for client in clients:
            result.append(
                {
                    "mac": str(client.get("mac", "")).lower(),
                    "ip": client.get("ip", ""),
                    "hostname": client.get("hostname") or client.get("name", ""),
                    "is_wireless": client.get("is_wired") is not True,
                    "rx_mbps": round(float(client.get("rx_bytes-r", 0) or 0) * 8 / 1e6, 3),
                    "tx_mbps": round(float(client.get("tx_bytes-r", 0) or 0) * 8 / 1e6, 3),
                    "rx_bytes": client.get("rx_bytes"),
                    "tx_bytes": client.get("tx_bytes"),
                    "blocked": bool(client.get("blocked")),
                }
            )
        return result

    async def _user_id(self, mac: str) -> str | None:
        users = await self._get(f"/s/{self.cfg.site or 'default'}/rest/user", {"mac": mac}) or []
        return users[0].get("_id") if users else None

    async def block_device(self, mac: str) -> dict[str, Any]:
        await self._cmd({"cmd": "block-sta", "mac": mac})
        return {"ok": True, "method": "stamgr block-sta"}

    async def unblock_device(self, mac: str) -> dict[str, Any]:
        await self._cmd({"cmd": "unblock-sta", "mac": mac})
        return {"ok": True, "method": "stamgr unblock-sta"}

    async def set_limits(self, mac: str, dl_mbps: float | None, ul_mbps: float | None) -> dict[str, Any]:
        site = self.cfg.site or "default"
        groups = await self._get(f"/s/{site}/rest/usergroup") or []
        profile = next((g for g in groups if g.get("name") == PROFILE_NAME), None)
        payload = {
            "name": PROFILE_NAME,
            "qos_rate_max_down": int((dl_mbps or 0) * 1000),
            "qos_rate_max_up": int((ul_mbps or 0) * 1000),
        }
        client = await self._client()
        if profile:
            resp = await client.put(f"{self._prefix}/s/{site}/rest/usergroup/{profile['_id']}", json=payload)
            group_id = group_id_from(resp)
        else:
            resp = await client.post(f"{self._prefix}/s/{site}/rest/usergroup", json=payload)
            group_id = group_id_from(resp)
        user_id = await self._user_id(mac)
        if not user_id:
            raise RouterError("Device is not known to the controller yet, so the profile cannot be assigned")
        resp = await client.put(f"{self._prefix}/s/{site}/rest/user/{user_id}", json={"usergroup_id": group_id})
        if resp.status_code >= 400:
            raise RouterError(f"Could not assign profile: {resp.text[:200]}")
        return {
            "ok": True,
            "method": f"bandwidth profile '{PROFILE_NAME}'",
            "down_kbps": payload["qos_rate_max_down"],
            "up_kbps": payload["qos_rate_max_up"],
        }

    async def close(self) -> None:
        if self._http:
            await self._http.aclose()


def group_id_from(resp: httpx.Response) -> str:
    try:
        return resp.json()["data"][0]["_id"]
    except (ValueError, KeyError, IndexError) as exc:
        raise RouterError(f"Unexpected UniFi response: {resp.text[:200]}") from exc
