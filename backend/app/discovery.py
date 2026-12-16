"""Authorized local-network device discovery using the OS ARP table and ICMP sweep."""

import asyncio
import ipaddress
import platform
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from . import collector

IS_WINDOWS = platform.system().lower() == "windows"

# A small built-in OUI table. Unknown vendors are looked up online (optional).
_OUI = {
    "00:1A:2B": "Ayecom",
    "00:50:56": "VMware",
    "00:0C:29": "VMware",
    "08:00:27": "VirtualBox",
    "3C:5A:B4": "Google",
    "F4:F5:D8": "Google",
    "B8:27:EB": "Raspberry Pi",
    "DC:A6:32": "Raspberry Pi",
    "E4:5F:01": "Raspberry Pi",
    "24:0A:C4": "Espressif",
    "3C:71:BF": "Espressif",
    "A4:CF:12": "Espressif",
    "50:02:91": "Espressif",
    "18:FE:34": "Espressif",
    "7C:DF:A1": "Espressif",
    "B4:E6:2D": "Espressif",
    "F0:9F:C2": "Ubiquiti",
    "24:5A:4C": "Ubiquiti",
    "74:AC:B9": "Ubiquiti",
    "78:8A:20": "Ubiquiti",
    "04:18:D6": "Ubiquiti",
    "64:D1:54": "MikroTik",
    "48:8F:5A": "MikroTik",
    "6C:3B:6B": "MikroTik",
    "2C:C8:1B": "MikroTik",
    "18:FD:74": "MikroTik",
    "50:C7:BF": "TP-Link",
    "B0:BE:76": "TP-Link",
    "F4:F2:6D": "TP-Link",
    "60:A4:B7": "TP-Link",
    "A4:2B:B0": "TP-Link",
    "14:CC:20": "TP-Link",
    "00:1D:7E": "Cisco-Linksys",
    "00:24:B2": "Netgear",
    "A0:40:A0": "Netgear",
    "44:94:FC": "Netgear",
    "C4:3D:C7": "Netgear",
    "F8:1A:67": "TP-Link",
    "00:1E:58": "D-Link",
    "F0:7D:68": "D-Link",
    "00:0D:93": "Apple",
    "AC:BC:32": "Apple",
    "F0:18:98": "Apple",
    "A4:83:E7": "Apple",
    "3C:22:FB": "Apple",
    "8C:85:90": "Apple",
    "D0:81:7A": "Apple",
    "88:66:5A": "Apple",
    "FC:25:3F": "Apple",
    "00:1B:63": "Apple",
    "B8:78:2E": "Apple",
    "70:56:81": "Apple",
    "04:0E:3C": "Intel",
    "3C:58:C2": "Intel",
    "8C:16:45": "Intel",
    "A0:36:9F": "Intel",
    "F8:16:54": "Intel",
    "00:1B:21": "Intel",
    "34:13:E8": "Intel",
    "00:15:5D": "Microsoft",
    "00:12:5A": "Microsoft",
    "7C:1E:52": "Microsoft",
    "28:18:78": "Microsoft",
    "00:25:96": "Samsung",
    "34:23:BA": "Samsung",
    "5C:0A:5B": "Samsung",
    "8C:77:12": "Samsung",
    "A0:21:95": "Samsung",
    "C8:19:F7": "Samsung",
    "E8:50:8B": "Samsung",
    "F8:04:2E": "Samsung",
    "00:1E:C2": "Apple",
    "04:FE:8D": "Huawei",
    "00:E0:FC": "Huawei",
    "48:46:FB": "Huawei",
    "70:54:F5": "Huawei",
    "88:53:D4": "Huawei",
    "B4:B0:24": "Huawei",
    "64:CC:2E": "Xiaomi",
    "78:11:DC": "Xiaomi",
    "8C:F6:81": "Xiaomi",
    "F0:B4:29": "Xiaomi",
    "28:6C:07": "Xiaomi",
    "50:8F:4C": "Xiaomi",
    "00:1F:3A": "LG",
    "10:F9:6F": "LG",
    "C4:36:6C": "LG",
    "A8:23:FE": "LG",
    "00:1E:A9": "Nintendo",
    "98:B6:E9": "Nintendo",
    "8C:56:C5": "Nintendo",
    "00:1D:0F": "Sony",
    "30:F9:ED": "Sony",
    "FC:0F:E6": "Sony",
    "00:1A:8C": "Sony",
    "00:04:4B": "NVIDIA",
    "48:B0:2D": "NVIDIA",
    "B8:AE:ED": "Elgato",
    "18:B4:30": "Nest",
    "F4:F5:E8": "Google",
    "1C:F2:9A": "Google",
    "54:60:09": "Google",
    "6C:AD:F8": "Google",
    "CC:32:E5": "Amazon",
    "68:37:E9": "Amazon",
    "74:C2:46": "Amazon",
    "FC:65:DE": "Amazon",
    "38:F7:3D": "Amazon",
    "44:65:0D": "Amazon",
    "A0:02:DC": "Amazon",
    "00:17:88": "Philips Hue",
    "EC:B5:FA": "Philips Hue",
    "D0:52:A8": "SmartThings",
    "50:1A:C5": "Cisco",
    "00:26:0B": "Cisco",
    "F0:9E:63": "Cisco",
    "70:3A:CB": "Google",
    "00:17:5A": "Cisco",
    "AC:84:C6": "TP-Link",
    "9C:A5:25": "Shenzhen",
    "44:32:C8": "Tenda",
    "C8:3A:35": "Tenda",
    "50:2B:73": "Tenda",
    "18:A6:F7": "TP-Link",
    "8C:3B:AD": "Netgear",
}

_vendor_cache: dict[str, str] = {}

TYPE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("tv", ("tv", "bravia", "roku", "fire", "chromecast", "appletv", "apple-tv", "webos", "tizen", "shield", "xiaomi-mitv")),
    ("phone", ("iphone", "android", "galaxy", "pixel", "redmi", "oneplus", "phone", "moto", "oppo", "vivo", "iphone")),
    ("laptop", ("laptop", "macbook", "thinkpad", "notebook", "ideapad", "elitebook", "zenbook", "surface")),
    ("desktop", ("desktop", "pc-", "-pc", "workstation", "optiplex", "imac", "mac-pro")),
    ("printer", ("printer", "epson", "canon", "brother", "laserjet", "deskjet", "officejet")),
    ("camera", ("camera", "cam-", "ipcam", "hikvision", "dahua", "arlo", "ring")),
    ("iot", ("esp", "tuya", "sonoff", "shelly", "bulb", "plug", "switch", "sensor", "nest", "echo", "alexa", "hue", "smart")),
    ("router", ("router", "unifi", "access-point", "openwrt", "routeros", "gateway", "ap-")),
    ("console", ("playstation", "xbox", "nintendo", "switch")),
    ("nas", ("nas", "synology", "qnap", "truenas")),
]


def guess_type(*hints: str | None) -> str:
    text = " ".join(h.lower() for h in hints if h)
    if not text:
        return "unknown"
    for kind, keys in TYPE_RULES:
        if any(k in text for k in keys):
            return kind
    return "unknown"


def normalize_mac(mac: str) -> str:
    cleaned = re.sub(r"[^0-9a-fA-F]", "", mac).lower()
    if len(cleaned) != 12:
        return mac.lower()
    return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))


def lookup_vendor(mac: str, allow_online: bool = True) -> str:
    mac = normalize_mac(mac)
    if mac in _vendor_cache:
        return _vendor_cache[mac]
    vendor = _OUI.get(mac[:8].upper().replace("-", ":"), "")
    if not vendor and allow_online:
        try:
            import httpx

            resp = httpx.get(f"https://api.macvendors.com/{mac}", timeout=4)
            if resp.status_code == 200:
                vendor = resp.text.strip()[:64]
        except Exception:
            vendor = ""
    _vendor_cache[mac] = vendor
    return vendor


def arp_table() -> list[dict[str, str]]:
    entries: dict[str, dict[str, str]] = {}
    if IS_WINDOWS:
        for line in collector._run(["arp", "-a"]).splitlines():
            m = re.match(r"\s*(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F-]{17})\s+(\w+)", line)
            if not m:
                continue
            ip, mac, kind = m.group(1), normalize_mac(m.group(2)), m.group(3)
            if kind.lower() == "static" and not ip.startswith("192.168"):
                continue
            if ip.endswith(".255") or ip.startswith(("224.", "239.", "255.")):
                continue
            entries[mac] = {"ip": ip, "mac": mac}
    elif platform.system().lower() == "linux":
        text = collector._run(["ip", "neigh"])
        for line in text.splitlines():
            m = re.match(r"(\d{1,3}(?:\.\d{1,3}){3})\s+dev\s+\S+\s+(?:lladdr\s+([0-9a-fA-F:]{17}))?", line)
            if m and m.group(2):
                entries[normalize_mac(m.group(2))] = {
                    "ip": m.group(1),
                    "mac": normalize_mac(m.group(2)),
                }
    return list(entries.values())


def _reverse_dns(ip: str) -> str:
    try:
        return socket.gethostbyaddr(ip)[0].split(".")[0]
    except (socket.herror, socket.gaierror, OSError):
        return ""


async def _ping_once(ip: str, timeout_ms: int = 450) -> bool:
    if IS_WINDOWS:
        cmd = ["ping", "-n", "1", "-w", str(timeout_ms), ip]
    else:
        cmd = ["ping", "-c", "1", "-W", "1", ip]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
        )
        code = await asyncio.wait_for(proc.wait(), timeout=timeout_ms / 1000 + 1.5)
        return code == 0
    except (OSError, asyncio.TimeoutError):
        return False


async def sweep(network_cidr: str, concurrency: int = 64) -> list[str]:
    try:
        net = ipaddress.ip_network(network_cidr, strict=False)
    except ValueError:
        return []
    hosts = [str(h) for h in net.hosts()][:512]
    sem = asyncio.Semaphore(concurrency)
    alive: list[str] = []

    async def check(ip: str) -> None:
        async with sem:
            if await _ping_once(ip):
                alive.append(ip)

    await asyncio.gather(*(check(ip) for ip in hosts))
    return alive


async def discover(
    cidr: str | None, do_sweep: bool = True, allow_online_vendor: bool = True
) -> list[dict[str, Any]]:
    """Return devices from ARP (+ optional sweep). All values are observed."""
    if do_sweep and cidr:
        await sweep(cidr)
    entries = arp_table()
    host_ip, _ = collector.host_ip_and_subnet()

    def enrich(entry: dict[str, str]) -> dict[str, Any]:
        ip, mac = entry["ip"], entry["mac"]
        vendor = lookup_vendor(mac, allow_online=allow_online_vendor)
        hostname = _reverse_dns(ip)
        return {
            "ip": ip,
            "mac": mac,
            "vendor": vendor,
            "hostname": hostname,
            "device_type": guess_type(hostname, vendor),
            "is_local_host": ip == host_ip,
            "online": True,
        }

    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor(max_workers=8) as pool:
        devices = await asyncio.gather(*(loop.run_in_executor(pool, enrich, e) for e in entries))
    return list(devices)
