"""Runtime state, background collectors, device sync, controls and alerts."""

import asyncio
import json
import logging
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from . import collector, discovery, routers, settings_store
from .config import DISCOVERY_INTERVAL, SAMPLE_INTERVAL
from .db import SessionLocal, session_scope
from .models import (
    Alert,
    DailyUsage,
    Device,
    DeviceTraffic,
    RouterConfig,
    Rule,
    SpeedTest,
    TrafficSample,
    utcnow,
)

log = logging.getLogger("netmind")


def iso(dt: datetime | None) -> str | None:
    return dt.replace(tzinfo=timezone.utc).isoformat() if dt else None


class Runtime:
    def __init__(self) -> None:
        self.link = collector.LinkMonitor()
        self.gateway: str | None = None
        self.host_ip: str | None = None
        self.subnet: str | None = None
        self.wifi: dict[str, Any] = {}
        self.router_status: dict[str, Any] = {}
        self.router_info: dict[str, Any] = {}
        self.throughput: dict[str, Any] = {"download_mbps": 0, "upload_mbps": 0}
        self.latency: dict[str, Any] = {"latency_ms": None, "packet_loss": None, "jitter_ms": None}
        self.online = False
        self.online_since: datetime | None = None
        self.offline_since: datetime | None = None
        self.history: deque = deque(maxlen=300)
        self.devices: list[dict[str, Any]] = []
        self.clients: set = set()
        self.speed_test_running = False
        self.last_sample_at: datetime | None = None
        self.started_at = utcnow()

    async def broadcast(self, payload: dict[str, Any]) -> None:
        dead = []
        message = json.dumps(payload, default=str)
        for ws in list(self.clients):
            try:
                await ws.send_text(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


rt = Runtime()


# --------------------------------------------------------------------------
# Router configuration helpers
# --------------------------------------------------------------------------
def get_router_config(db) -> RouterConfig:
    cfg = db.get(RouterConfig, 1)
    if not cfg:
        cfg = RouterConfig(id=1, host=collector.default_gateway() or "192.168.1.1")
        db.add(cfg)
        db.commit()
    return cfg


def router_public(cfg: RouterConfig) -> dict[str, Any]:
    try:
        caps = json.loads(cfg.capabilities or "{}")
    except ValueError:
        caps = {}
    status = cfg.status
    if cfg.platform == "local" and status in ("connected", "unconfigured"):
        status = "limited" if cfg.enabled else "unconfigured"
    return {
        "platform": cfg.platform,
        "host": cfg.host,
        "port": cfg.port,
        "use_tls": cfg.use_tls,
        "username": cfg.username,
        "site": cfg.site,
        "ssid": cfg.ssid,
        "enabled": cfg.enabled,
        "status": status,
        "last_error": cfg.last_error,
        "capabilities": caps,
        "has_password": bool(cfg.password_enc),
        "has_token": bool(cfg.api_token_enc),
        "last_checked": iso(cfg.last_checked),
    }


# --------------------------------------------------------------------------
# Alerts / usage helpers
# --------------------------------------------------------------------------
def add_alert(
    severity: str,
    category: str,
    title: str,
    message: str = "",
    device_mac: str = "",
    dedupe_minutes: int = 0,
    db=None,
) -> None:
    """Write an alert. Pass db when the caller already holds a transaction."""
    owns_session = db is None
    session = session_scope() if owns_session else None
    try:
        if owns_session:
            db = session.__enter__()
        if dedupe_minutes:
            since = utcnow() - timedelta(minutes=dedupe_minutes)
            existing = (
                db.query(Alert)
                .filter(Alert.category == category, Alert.title == title, Alert.ts >= since)
                .first()
            )
            if existing:
                return
        db.add(
            Alert(
                severity=severity,
                category=category,
                title=title,
                message=message,
                device_mac=device_mac,
            )
        )
        db.flush()
    finally:
        if owns_session and session is not None:
            session.__exit__(None, None, None)


def add_usage(db, device_id: int, rx_delta: float, tx_delta: float) -> None:
    if rx_delta <= 0 and tx_delta <= 0:
        return
    day = utcnow().strftime("%Y-%m-%d")
    row = (
        db.query(DailyUsage)
        .filter(DailyUsage.day == day, DailyUsage.device_id == device_id)
        .first()
    )
    if not row:
        row = DailyUsage(day=day, device_id=device_id, rx_bytes=0, tx_bytes=0)
        db.add(row)
    row.rx_bytes += max(rx_delta, 0)
    row.tx_bytes += max(tx_delta, 0)


def usage_totals(db, days: int = 1) -> dict[str, Any]:
    since = (utcnow() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    rows = db.query(DailyUsage).filter(DailyUsage.day >= since).all()
    return {
        "days": days,
        "rx_bytes": sum(r.rx_bytes for r in rows),
        "tx_bytes": sum(r.tx_bytes for r in rows),
        "tracked": bool(rows),
        "source": "router counters" if rows else "unavailable",
    }


# --------------------------------------------------------------------------
# Device sync
# --------------------------------------------------------------------------
def _device_dict(d: Device) -> dict[str, Any]:
    return {
        "id": d.id,
        "mac": d.mac,
        "ip": d.ip,
        "hostname": d.hostname,
        "name": d.name or d.hostname or d.vendor or d.mac,
        "vendor": d.vendor,
        "device_type": d.device_type,
        "is_wireless": d.is_wireless,
        "source": d.source,
        "trusted": d.trusted,
        "blocked": d.blocked,
        "paused": d.paused,
        "priority": d.priority,
        "dl_limit_mbps": d.dl_limit_mbps,
        "ul_limit_mbps": d.ul_limit_mbps,
        "online": d.online,
        "limit_enforced": d.limit_enforced,
        "block_enforced": d.block_enforced,
        "last_control_error": d.last_control_error,
        "rx_bytes": d.rx_bytes,
        "tx_bytes": d.tx_bytes,
        "first_seen": iso(d.first_seen),
        "last_seen": iso(d.last_seen),
    }


async def sync_devices(full_sweep: bool = False, allow_vendor_lookup: bool = True) -> list[dict[str, Any]]:
    with SessionLocal() as db:
        cfg = get_router_config(db)
    adapter = routers.active_adapter(cfg)
    router_clients: list[dict[str, Any]] = []
    if cfg.enabled and adapter.capabilities().get("device_discovery"):
        try:
            router_clients = await adapter.list_clients()
        except routers.RouterError as exc:
            log.warning("Router client listing failed: %s", exc)
            add_alert(
                "warning",
                "router",
                "Router client discovery failed",
                str(exc),
                dedupe_minutes=30,
            )
    local_clients = await discovery.discover(
        rt.subnet, do_sweep=full_sweep, allow_online_vendor=allow_vendor_lookup
    )

    merged: dict[str, dict[str, Any]] = {}
    for item in local_clients:
        merged[item["mac"]] = dict(item, source="local")
    for item in router_clients:
        mac = discovery.normalize_mac(item.get("mac", ""))
        if not mac:
            continue
        current = merged.get(mac, {"mac": mac, "source": "router"})
        current.update({k: v for k, v in item.items() if v not in (None, "")})
        current["mac"] = mac
        current["source"] = "router"
        if not current.get("vendor"):
            current["vendor"] = discovery.lookup_vendor(mac, allow_online=allow_vendor_lookup)
        current["device_type"] = discovery.guess_type(
            current.get("hostname"), current.get("vendor"), current.get("device_type")
        )
        current["online"] = True
        merged[mac] = current

    result: list[dict[str, Any]] = []
    with session_scope() as db:
        all_devices = {d.mac: d for d in db.query(Device).all()}
        seen = set()
        for mac, item in merged.items():
            seen.add(mac)
            device = all_devices.get(mac)
            new = device is None
            if new:
                device = Device(mac=mac, name="", first_seen=utcnow())
                db.add(device)
                db.flush()
                device.name = item.get("hostname") or item.get("vendor") or f"Device {mac[-5:]}"
            device.ip = item.get("ip") or device.ip
            device.hostname = item.get("hostname") or device.hostname
            device.vendor = item.get("vendor") or device.vendor
            if item.get("device_type") and item["device_type"] != "unknown":
                device.device_type = item["device_type"]
            is_gateway = bool(rt.gateway and item.get("ip") == rt.gateway)
            if is_gateway:
                device.device_type = "router"
                auto_name = not device.name or device.name.startswith("Device ") or device.name == device.vendor
                if auto_name:
                    device.name = f"Router ({device.vendor})" if device.vendor else "Home router"
            if item.get("is_wireless") is not None:
                device.is_wireless = item["is_wireless"]
            device.source = item.get("source", device.source)
            device.online = True
            device.last_seen = utcnow()

            # Cumulative counters from the router -> daily usage deltas.
            rx = item.get("rx_bytes")
            tx = item.get("tx_bytes")
            if rx is not None and tx is not None:
                if device.rx_bytes is not None and device.tx_bytes is not None:
                    add_usage(db, device.id, float(rx) - device.rx_bytes, float(tx) - device.tx_bytes)
                device.rx_bytes = float(rx)
                device.tx_bytes = float(tx)

            rate_fields = {k: item.get(k) for k in ("rx_mbps", "tx_mbps")}
            if any(v is not None for v in rate_fields.values()):
                db.add(
                    DeviceTraffic(
                        device_id=device.id,
                        rx_mbps=float(rate_fields.get("rx_mbps") or 0),
                        tx_mbps=float(rate_fields.get("tx_mbps") or 0),
                    )
                )
            if new and settings_store.get("alert_new_device", True):
                add_alert(
                    "info",
                    "device",
                    "New device discovered",
                    f"{device.name} ({mac}) joined at {device.ip or 'unknown IP'}",
                    device_mac=mac,
                    db=db,
                )
            result.append(_device_dict(device))

        stale_before = utcnow() - timedelta(minutes=3)
        for mac, device in all_devices.items():
            if mac not in seen and device.last_seen < stale_before:
                device.online = False
                result.append(_device_dict(device))

    result.sort(key=lambda d: (not d["online"], d["name"].lower()))
    rt.devices = result
    await rt.broadcast({"type": "devices", "devices": result, "ts": iso(utcnow())})
    return result


# --------------------------------------------------------------------------
# Controls
# --------------------------------------------------------------------------
class ControlError(Exception):
    pass


def _control_outcome(ok: bool, message: str, enforced: bool, method: str = "") -> dict[str, Any]:
    return {"ok": ok, "message": message, "enforced": enforced, "method": method}


async def control_device(
    db,
    device: Device,
    action: str,
    params: dict[str, Any] | None = None,
    actor: str = "user",
) -> dict[str, Any]:
    params = params or {}
    cfg = get_router_config(db)
    adapter = routers.active_adapter(cfg)

    if action == "rename":
        device.name = str(params.get("name", "")).strip()[:120] or device.name
        add_alert("info", "config", "Device renamed", f"{device.mac} is now '{device.name}'", device.mac, db=db)
        return _control_outcome(True, "Name saved", True, "local database")

    if action == "trust":
        device.trusted = bool(params.get("trusted", True))
        add_alert(
            "info",
            "config",
            "Trusted device changed",
            f"{device.name} trusted={device.trusted}",
            device.mac,
            db=db,
        )
        return _control_outcome(True, "Trust setting saved", True, "local database")

    if action in ("block", "unblock", "pause", "resume"):
        should_block = action in ("block", "pause")
        try:
            result = await (
                adapter.block_device(device.mac) if should_block else adapter.unblock_device(device.mac)
            )
        except routers.UnsupportedFeature as exc:
            device.last_control_error = str(exc)
            return _control_outcome(False, str(exc), False, "no router API")
        except routers.RouterError as exc:
            device.last_control_error = str(exc)
            add_alert("warning", "control", "Router operation failed", str(exc), device.mac, db=db)
            return _control_outcome(False, str(exc), False)
        device.last_control_error = ""
        if action == "block":
            device.blocked = True
            device.block_enforced = True
        elif action == "unblock":
            device.blocked = False
            device.block_enforced = False
        elif action == "pause":
            device.paused = True
            device.block_enforced = True
        else:
            device.paused = False
            device.block_enforced = False
        add_alert(
            "info",
            "config",
            f"Device {action}d",
            f"{device.name} ({device.mac}) by {actor}. Method: {result.get('method', 'router')}",
            device.mac,
            db=db,
        )
        return _control_outcome(True, f"Device {action}d on the router", True, result.get("method", ""))

    if action == "limits":
        dl = params.get("dl_limit_mbps")
        ul = params.get("ul_limit_mbps")
        dl = float(dl) if dl not in (None, "", 0) else None
        ul = float(ul) if ul not in (None, "", 0) else None
        device.dl_limit_mbps = dl
        device.ul_limit_mbps = ul
        try:
            result = await adapter.set_limits(device.mac, dl, ul)
        except routers.UnsupportedFeature as exc:
            device.limit_enforced = False
            device.last_control_error = str(exc)
            return _control_outcome(
                False,
                f"Limit saved as a policy, but not enforced: {exc}",
                False,
                "policy only",
            )
        except routers.RouterError as exc:
            device.limit_enforced = False
            device.last_control_error = str(exc)
            add_alert("warning", "control", "Speed limit failed", str(exc), device.mac, db=db)
            return _control_outcome(False, str(exc), False)
        device.limit_enforced = True
        device.last_control_error = ""
        add_alert(
            "info",
            "config",
            "Speed limit applied",
            f"{device.name}: down {dl or 'unlimited'} Mbps, up {ul or 'unlimited'} Mbps ({result.get('method')})",
            device.mac,
            db=db,
        )
        return _control_outcome(True, "Speed limit applied on the router", True, result.get("method", ""))

    if action == "priority":
        level = params.get("priority", "normal")
        device.priority = level
        try:
            result = await adapter.set_priority(device.mac, level)
        except routers.UnsupportedFeature as exc:
            device.last_control_error = str(exc)
            return _control_outcome(False, str(exc), False)
        except routers.RouterError as exc:
            device.last_control_error = str(exc)
            return _control_outcome(False, str(exc), False)
        device.last_control_error = ""
        add_alert("info", "config", "Priority changed", f"{device.name} -> {level}", device.mac, db=db)
        return _control_outcome(True, f"Priority set to {level}", True, result.get("method", ""))

    raise ControlError(f"Unknown action '{action}'")


# --------------------------------------------------------------------------
# Snapshot
# --------------------------------------------------------------------------
def _uptime_seconds() -> int | None:
    if rt.router_status.get("uptime_s") is not None:
        try:
            return int(rt.router_status["uptime_s"])
        except (ValueError, TypeError):
            return None
    if rt.online_since:
        return int((utcnow() - rt.online_since).total_seconds())
    return None


def build_snapshot() -> dict[str, Any]:
    with SessionLocal() as db:
        cfg = db.get(RouterConfig, 1)
        total = db.query(Device).count()
        online = db.query(Device).filter(Device.online.is_(True)).count()
        blocked = db.query(Device).filter(Device.blocked.is_(True)).count()
        unacked = db.query(Alert).filter(Alert.acknowledged.is_(False)).count()
    caps = {}
    if cfg:
        try:
            caps = json.loads(cfg.capabilities or "{}")
        except ValueError:
            caps = {}
    return {
        "type": "snapshot",
        "ts": iso(utcnow()),
        "connection": "online" if rt.online else "offline",
        "download_mbps": rt.throughput.get("download_mbps", 0),
        "upload_mbps": rt.throughput.get("upload_mbps", 0),
        "latency_ms": rt.latency.get("latency_ms"),
        "packet_loss": rt.latency.get("packet_loss"),
        "jitter_ms": rt.latency.get("jitter_ms"),
        "ssid": rt.wifi.get("ssid") or (cfg.ssid if cfg else None),
        "signal_percent": rt.wifi.get("signal_percent"),
        "radio_type": rt.wifi.get("radio_type"),
        "channel": rt.wifi.get("channel"),
        "link_rx_mbps": rt.wifi.get("rx_link_mbps"),
        "link_tx_mbps": rt.wifi.get("tx_link_mbps"),
        "host_ip": rt.host_ip,
        "gateway": rt.gateway or (cfg.host if cfg else None),
        "devices_total": total,
        "devices_online": online,
        "devices_blocked": blocked,
        "unacked_alerts": unacked,
        "uptime_s": _uptime_seconds(),
        "router": {
            "platform": cfg.platform if cfg else "local",
            "status": (
                "limited"
                if cfg and cfg.platform == "local" and cfg.status in ("connected", "limited")
                else (cfg.status if cfg else "unconfigured")
            ),
            "enabled": cfg.enabled if cfg else False,
            "capabilities": caps,
            "wan_up": rt.router_status.get("wan_up"),
            "ssid": rt.router_status.get("ssid") or (cfg.ssid if cfg else ""),
        },
        "wifi": rt.wifi,
        "mode": settings_store.get("management_mode", "manual"),
        "monitored_by": "host agent",
    }


# --------------------------------------------------------------------------
# Background loops
# --------------------------------------------------------------------------
async def throughput_loop() -> None:
    while True:
        try:
            rt.throughput = rt.link.sample()
            rt.last_sample_at = utcnow()
            online = rt.online
            with session_scope() as db:
                db.add(
                    TrafficSample(
                        download_mbps=rt.throughput["download_mbps"],
                        upload_mbps=rt.throughput["upload_mbps"],
                        latency_ms=rt.latency.get("latency_ms"),
                        packet_loss=rt.latency.get("packet_loss"),
                        online=online,
                    )
                )
            await rt.broadcast(build_snapshot())
        except Exception:
            log.exception("throughput loop failed")
        await asyncio.sleep(SAMPLE_INTERVAL)


async def latency_loop() -> None:
    while True:
        gateway = rt.gateway or collector.default_gateway() or "1.1.1.1"
        result = await collector.ping(gateway, count=3, timeout_ms=1000)
        rt.latency = {
            "latency_ms": result.get("latency_ms"),
            "packet_loss": result.get("packet_loss"),
            "jitter_ms": result.get("jitter_ms"),
        }
        was_online = rt.online
        rt.online = result.get("latency_ms") is not None
        if rt.online and not was_online:
            rt.online_since = utcnow()
            rt.offline_since = None
            add_alert("info", "network", "Internet connection restored", f"Gateway {gateway} answers again")
        elif not rt.online and was_online:
            rt.offline_since = utcnow()
            add_alert(
                "critical",
                "network",
                "Internet connection lost",
                f"Gateway {gateway} does not answer ICMP. Check the router and ISP link.",
                dedupe_minutes=10,
            )
        await rt.broadcast(build_snapshot())
        await asyncio.sleep(5)


async def wifi_loop() -> None:
    while True:
        try:
            rt.wifi = collector.wifi_status()
        except Exception:
            log.exception("wifi loop failed")
        await asyncio.sleep(20)


async def router_loop() -> None:
    while True:
        try:
            with SessionLocal() as db:
                cfg = db.get(RouterConfig, 1)
                if not cfg:
                    cfg = get_router_config(db)
                if cfg.enabled and cfg.platform != "local":
                    adapter = routers.active_adapter(cfg)
                    try:
                        status = await adapter.get_status()
                        rt.router_status = status
                        if status.get("ssid"):
                            rt.wifi.setdefault("ssid", status["ssid"])
                        caps = adapter.capabilities()
                        cfg.capabilities = json.dumps(caps)
                        cfg.status = "connected"
                        cfg.last_error = ""
                        rt.router_info = {
                            "platform": cfg.platform,
                            "status": "connected",
                            "capabilities": caps,
                            "status_detail": status,
                        }
                    except routers.RouterError as exc:
                        cfg.status = "error"
                        cfg.last_error = str(exc)
                        rt.router_info = {"platform": cfg.platform, "status": "error", "error": str(exc)}
                        add_alert(
                            "warning" if settings_store.get("alert_router_offline", True) else "info",
                            "router",
                            "Router connection problem",
                            str(exc),
                            dedupe_minutes=15,
                            db=db,
                        )
                    cfg.last_checked = utcnow()
                    db.commit()
        except Exception:
            log.exception("router loop failed")
        await asyncio.sleep(60)


async def discovery_loop() -> None:
    await asyncio.sleep(2)
    first = True
    while True:
        try:
            await sync_devices(full_sweep=first)
            first = False
        except Exception:
            log.exception("device discovery failed")
        await asyncio.sleep(DISCOVERY_INTERVAL)


async def threshold_loop() -> None:
    """Raise alerts for bandwidth thresholds configured in settings."""
    while True:
        try:
            threshold = float(settings_store.get("alert_bandwidth_threshold_mbps", 0) or 0)
            total = rt.throughput.get("download_mbps", 0) + rt.throughput.get("upload_mbps", 0)
            if threshold > 0 and total > threshold:
                add_alert(
                    "warning",
                    "bandwidth",
                    "Bandwidth threshold exceeded",
                    f"Current rate {total:.1f} Mbps is above the {threshold:.1f} Mbps threshold",
                    dedupe_minutes=10,
                )
        except Exception:
            log.exception("threshold loop failed")
        await asyncio.sleep(15)


async def prune_loop() -> None:
    while True:
        try:
            cutoff = utcnow() - timedelta(days=7)
            with session_scope() as db:
                db.query(TrafficSample).filter(TrafficSample.ts < cutoff).delete()
                db.query(DeviceTraffic).filter(DeviceTraffic.ts < cutoff).delete()
        except Exception:
            log.exception("prune loop failed")
        await asyncio.sleep(3600)


def public_device(db, mac_or_id: str) -> dict[str, Any] | None:
    q = db.query(Device)
    if str(mac_or_id).isdigit():
        device = q.filter(Device.id == int(mac_or_id)).first()
    else:
        device = q.filter(Device.mac == discovery.normalize_mac(mac_or_id)).first()
    return _device_dict(device) if device else None


def network_summary(db) -> dict[str, Any]:
    """Facts only: every value here is measured or read from the router."""
    devices = db.query(Device).all()
    day = usage_totals(db, 1)
    week = usage_totals(db, 7)
    month = usage_totals(db, 30)
    cfg = get_router_config(db)
    recent_alerts = (
        db.query(Alert).order_by(Alert.ts.desc()).limit(10).all()
    )
    return {
        "measured_at": iso(utcnow()),
        "connection": "online" if rt.online else "offline",
        "download_mbps": rt.throughput.get("download_mbps", 0),
        "upload_mbps": rt.throughput.get("upload_mbps", 0),
        "latency_ms": rt.latency.get("latency_ms"),
        "packet_loss_percent": rt.latency.get("packet_loss"),
        "jitter_ms": rt.latency.get("jitter_ms"),
        "ssid": rt.wifi.get("ssid"),
        "signal_percent": rt.wifi.get("signal_percent"),
        "link_rate_mbps": rt.wifi.get("rx_link_mbps"),
        "ssid_channel": rt.wifi.get("channel"),
        "gateway": rt.gateway,
        "host_ip": rt.host_ip,
        "router": {
            "platform": cfg.platform,
            "enabled": cfg.enabled,
            "status": cfg.status,
            "capabilities": json.loads(cfg.capabilities or "{}") if cfg.capabilities else {},
            "wan_up": rt.router_status.get("wan_up"),
        },
        "usage_today": day,
        "usage_week": week,
        "usage_month": month,
        "devices": [
            {
                "name": d.name or d.hostname or d.mac,
                "mac": d.mac,
                "ip": d.ip,
                "vendor": d.vendor,
                "type": d.device_type,
                "online": d.online,
                "wireless": d.is_wireless,
                "trusted": d.trusted,
                "blocked": d.blocked,
                "paused": d.paused,
                "priority": d.priority,
                "dl_limit_mbps": d.dl_limit_mbps,
                "ul_limit_mbps": d.ul_limit_mbps,
                "limit_enforced": d.limit_enforced,
                "rx_bytes": d.rx_bytes,
                "tx_bytes": d.tx_bytes,
                "first_seen": iso(d.first_seen),
                "last_seen": iso(d.last_seen),
            }
            for d in devices
        ],
        "recent_alerts": [
            {
                "ts": iso(a.ts),
                "severity": a.severity,
                "category": a.category,
                "title": a.title,
                "message": a.message,
            }
            for a in recent_alerts
        ],
        "mode": settings_store.get("management_mode", "manual"),
        "notes": [
            "Per-device bandwidth is only available when the router provides it (UniFi).",
            "Host throughput comes from this computer's network counters.",
        ],
    }


async def run_speed_test() -> dict[str, Any]:
    if rt.speed_test_running:
        return {"ok": False, "message": "A speed test is already running"}
    rt.speed_test_running = True
    try:
        result = await collector.speed_test()
        with session_scope() as db:
            db.add(
                SpeedTest(
                    download_mbps=result.get("download_mbps"),
                    upload_mbps=result.get("upload_mbps"),
                    latency_ms=result.get("latency_ms"),
                    jitter_ms=result.get("jitter_ms"),
                    source=result.get("source", "cloudflare"),
                    error=result.get("error", ""),
                )
            )
        if result.get("error"):
            add_alert("warning", "network", "Speed test failed", result["error"])
        return {"ok": not result.get("error"), **result}
    finally:
        rt.speed_test_running = False


async def test_router(cfg: RouterConfig) -> dict[str, Any]:
    adapter = routers.build_adapter(cfg)
    try:
        result = await adapter.test()
        return result
    except routers.RouterAuthError as exc:
        return {"ok": False, "status": "auth_error", "message": str(exc)}
    except routers.RouterError as exc:
        return {"ok": False, "status": "error", "message": str(exc)}
    except Exception as exc:
        return {"ok": False, "status": "error", "message": f"{type(exc).__name__}: {exc}"}
    finally:
        await adapter.close()
