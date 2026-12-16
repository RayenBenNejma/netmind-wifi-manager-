"""Real host-side network monitoring: throughput, latency, Wi-Fi link, speed test.

No statistic in this module is invented. Values come from the operating system
(psutil / netsh / ip) or from measured HTTP round trips. When a value cannot be
measured, it is returned as ``None``.
"""

import asyncio
import platform
import re
import statistics
import subprocess
import time
from typing import Any

import httpx
import psutil

IS_WINDOWS = platform.system().lower() == "windows"
IS_LINUX = platform.system().lower() == "linux"
IS_MAC = platform.system().lower() == "darwin"


def _run(cmd: list[str], timeout: float = 8) -> str:
    try:
        out = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            errors="replace",
            creationflags=0x08000000 if IS_WINDOWS else 0,
        )
        return (out.stdout or "") + (out.stderr or "")
    except (OSError, subprocess.TimeoutExpired):
        return ""


class LinkMonitor:
    """Computes host interface throughput from OS counters."""

    def __init__(self) -> None:
        self._last = psutil.net_io_counters()
        self._last_ts = time.monotonic()
        self.rx_total = self._last.bytes_recv
        self.tx_total = self._last.bytes_sent

    def sample(self) -> dict[str, float]:
        now = time.monotonic()
        counters = psutil.net_io_counters()
        elapsed = max(now - self._last_ts, 0.001)
        down = (counters.bytes_recv - self._last.bytes_recv) * 8 / elapsed / 1_000_000
        up = (counters.bytes_sent - self._last.bytes_sent) * 8 / elapsed / 1_000_000
        self._last = counters
        self._last_ts = now
        self.rx_total = counters.bytes_recv
        self.tx_total = counters.bytes_sent
        return {
            "download_mbps": round(max(down, 0), 3),
            "upload_mbps": round(max(up, 0), 3),
            "rx_bytes_total": counters.bytes_recv,
            "tx_bytes_total": counters.bytes_sent,
        }


def wifi_status() -> dict[str, Any]:
    """SSID, signal and link rates for the active Wi-Fi interface."""
    info: dict[str, Any] = {
        "ssid": None,
        "signal_percent": None,
        "radio_type": None,
        "channel": None,
        "rx_link_mbps": None,
        "tx_link_mbps": None,
        "interface": None,
    }
    if IS_WINDOWS:
        text = _run(["netsh", "wlan", "show", "interfaces"])
        current: dict[str, str] = {}
        blocks: list[dict[str, str]] = []
        for raw in text.splitlines():
            if ":" not in raw:
                continue
            key, _, value = raw.partition(":")
            key, value = key.strip(), value.strip()
            if not key:
                continue
            if key.lower() == "name" and current:
                blocks.append(current)
                current = {}
            current[key.lower()] = value
        if current:
            blocks.append(current)
        for b in blocks:
            if (b.get("state") or "").lower() == "connected" or b.get("ssid"):
                info["interface"] = b.get("name")
                info["ssid"] = b.get("ssid") or None
                radio = b.get("radio type")
                info["radio_type"] = radio or None
                sig = b.get("signal")
                if sig and "%" in sig:
                    try:
                        info["signal_percent"] = int(sig.replace("%", "").strip())
                    except ValueError:
                        pass
                ch = b.get("channel")
                info["channel"] = ch or None
                for key in ("receive rate (mbps)", "transmit rate (mbps)"):
                    val = b.get(key)
                    if val:
                        try:
                            num = float(val.split()[0])
                        except ValueError:
                            continue
                        if key.startswith("receive"):
                            info["rx_link_mbps"] = num
                        else:
                            info["tx_link_mbps"] = num
                if info["ssid"] or b.get("state", "").lower() == "connected":
                    break
    elif IS_LINUX:
        text = _run(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,CHAN,RATE", "dev", "wifi"])
        for line in text.splitlines():
            parts = line.split(":")
            if parts and parts[0] == "yes" and len(parts) >= 3:
                info["ssid"] = parts[1] or None
                try:
                    info["signal_percent"] = int(parts[2])
                except ValueError:
                    pass
                if len(parts) > 3:
                    info["channel"] = parts[3] or None
                if len(parts) > 4:
                    m = re.search(r"([\d.]+)", parts[4])
                    if m:
                        info["rx_link_mbps"] = float(m.group(1))
                break
    return info


def default_gateway() -> str | None:
    if IS_WINDOWS:
        text = _run(["ipconfig"])
        gateway = None
        collecting = False
        for line in text.splitlines():
            lower = line.lower()
            marker = "default gateway" in lower or "passerelle" in lower
            if marker:
                collecting = True
            if collecting:
                m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", line)
                if m:
                    gateway = m.group(1)
                elif not line.strip():
                    collecting = False
        return gateway
    if IS_LINUX:
        text = _run(["ip", "route", "show", "default"])
        m = re.search(r"via\s+(\d{1,3}(?:\.\d{1,3}){3})", text)
        return m.group(1) if m else None
    if IS_MAC:
        text = _run(["route", "-n", "get", "default"])
        m = re.search(r"gateway:\s*(\d{1,3}(?:\.\d{1,3}){3})", text)
        return m.group(1) if m else None
    return None


def _route_source_ip(gateway: str | None) -> str | None:
    """The IPv4 source address the OS uses to reach the gateway."""
    import socket

    if not gateway:
        return None
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((gateway, 53))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


def _usable(ip: str) -> bool:
    return not (
        ip.startswith(("127.", "169.254.", "0.0.0.0")) or ip == "255.255.255.255"
    )


def host_ip_and_subnet() -> tuple[str | None, str | None]:
    """Primary LAN IPv4 address and /24 network (CIDR)."""
    gateway = default_gateway()
    route_ip = _route_source_ip(gateway)
    candidates: list[str] = []
    try:
        for name, addrs in psutil.net_if_addrs().items():
            if "wi-fi direct" in name.lower() or "vethernet" in name.lower():
                continue
            for a in addrs:
                if a.family.name == "AF_INET" and _usable(a.address):
                    candidates.append(a.address)
    except Exception:
        pass
    ip = route_ip if route_ip and _usable(route_ip) else (candidates[0] if candidates else None)
    subnet = ".".join(ip.split(".")[:3]) + ".0/24" if ip else None
    return ip, subnet


async def ping(target: str, count: int = 4, timeout_ms: int = 1200) -> dict[str, Any]:
    """ICMP ping. Returns latency and packet loss, or an error."""
    if not target:
        return {"latency_ms": None, "packet_loss": None, "error": "No target"}
    if IS_WINDOWS:
        cmd = ["ping", "-n", str(count), "-w", str(timeout_ms), target]
    else:
        cmd = ["ping", "-c", str(count), "-W", str(max(1, timeout_ms // 1000)), target]
    started = time.perf_counter()
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=count * 2.5)
        text = out.decode(errors="replace")
    except (OSError, asyncio.TimeoutError) as exc:
        return {"latency_ms": None, "packet_loss": None, "error": str(exc)}
    times = [float(m) for m in re.findall(r"(?:time|temps|tiempo)[=<]\s*(\d+(?:\.\d+)?)\s*ms", text)]
    loss = None
    m = re.search(r"\((\d+(?:\.\d+)?)%\s*(?:loss|perte|pérdida)", text, re.I)
    if not m:
        m = re.search(r"(\d+(?:\.\d+)?)%\s*(?:packet\s+loss|paquets)", text, re.I)
    if m:
        loss = float(m.group(1))
    else:
        replies = len(re.findall(r"(?:TTL|ttl)[=\s]", text))
        if replies:
            loss = round(100 * (1 - replies / count), 1)
    latency = round(statistics.mean(times), 1) if times else None
    return {
        "latency_ms": latency,
        "packet_loss": loss,
        "jitter_ms": round(statistics.pstdev(times), 1) if len(times) > 1 else None,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        "raw_ok": bool(times),
    }


async def measure_download_mbps(max_bytes: int = 20_000_000) -> tuple[float, float]:
    """Measure real download throughput against Cloudflare's speed endpoint."""
    url = f"https://speed.cloudflare.com/__down?bytes={max_bytes}"
    async with httpx.AsyncClient(timeout=45, follow_redirects=True) as client:
        await client.get("https://speed.cloudflare.com/__down?bytes=1000")
        started = time.perf_counter()
        received = 0
        async with client.stream("GET", url) as resp:
            resp.raise_for_status()
            async for chunk in resp.aiter_bytes(65536):
                received += len(chunk)
        elapsed = max(time.perf_counter() - started, 0.001)
    return round(received * 8 / elapsed / 1_000_000, 2), round(elapsed, 2)


async def measure_upload_mbps(size_bytes: int = 8_000_000) -> tuple[float, float]:
    payload = b"\0" * size_bytes
    async with httpx.AsyncClient(timeout=60) as client:
        started = time.perf_counter()
        resp = await client.post("https://speed.cloudflare.com/__up", content=payload)
        resp.raise_for_status()
        elapsed = max(time.perf_counter() - started, 0.001)
    return round(size_bytes * 8 / elapsed / 1_000_000, 2), round(elapsed, 2)


async def speed_test() -> dict[str, Any]:
    """Full speed test using real HTTP transfers (Cloudflare)."""
    result: dict[str, Any] = {
        "download_mbps": None,
        "upload_mbps": None,
        "latency_ms": None,
        "jitter_ms": None,
        "source": "cloudflare",
        "error": "",
    }
    try:
        probe = await ping("1.1.1.1", count=4)
        result["latency_ms"] = probe.get("latency_ms")
        result["jitter_ms"] = probe.get("jitter_ms")
        down, _ = await measure_download_mbps()
        result["download_mbps"] = down
        up, _ = await measure_upload_mbps()
        result["upload_mbps"] = up
    except Exception as exc:  # network failures are reported, not hidden
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def interface_counters() -> dict[str, Any]:
    counters = psutil.net_io_counters()
    return {
        "rx_bytes_total": counters.bytes_recv,
        "tx_bytes_total": counters.bytes_sent,
        "rx_packets_total": counters.packets_recv,
        "tx_packets_total": counters.packets_sent,
        "errors_in": counters.errin,
        "errors_out": counters.errout,
        "drop_in": counters.dropin,
        "drop_out": counters.dropout,
    }
