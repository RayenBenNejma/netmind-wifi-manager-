"""REST API for NetMind AI."""

import json
import platform
import socket
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import ai, automation, collector, discovery, routers, services, settings_store
from .config import VERSION
from .db import get_db
from .models import (
    AIAction,
    Alert,
    Conversation,
    DailyUsage,
    Device,
    DeviceTraffic,
    Message,
    RouterConfig,
    Rule,
    Schedule,
    SessionToken,
    Setting,
    SpeedTest,
    TrafficSample,
    User,
    utcnow,
)
from .security import (
    Auth,
    create_session,
    decrypt,
    encrypt,
    hash_password,
    require_auth,
    users_exist,
    verify_password,
)

public = APIRouter(prefix="/api")
api = APIRouter(prefix="/api", dependencies=[Auth])

STARTED = utcnow()


# --------------------------------------------------------------------------
# Auth
# --------------------------------------------------------------------------
class Credentials(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)


@public.get("/auth/status")
def auth_status(request: Request):
    required = users_exist()
    authenticated = False
    if required:
        try:
            require_auth(request)
            authenticated = True
        except HTTPException:
            authenticated = False
    return {"auth_required": required, "authenticated": authenticated}


@public.post("/auth/setup")
def auth_setup(body: Credentials, db: Session = Depends(get_db)):
    if users_exist():
        raise HTTPException(400, "An account already exists")
    salt, digest = hash_password(body.password)
    db.add(User(username=body.username, password_hash=digest, salt=salt))
    db.commit()
    return {"token": create_session(body.username), "username": body.username}


@public.post("/auth/login")
def auth_login(body: Credentials, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    if not user or not verify_password(body.password, user.salt, user.password_hash):
        raise HTTPException(401, "Wrong username or password")
    return {"token": create_session(user.username), "username": user.username}


@api.post("/auth/logout")
def auth_logout(request: Request, db: Session = Depends(get_db)):
    token = request.headers.get("authorization", "")[7:].strip() or request.cookies.get("nmai_token", "")
    row = db.query(SessionToken).filter(SessionToken.token == token).first()
    if row:
        db.delete(row)
    return {"ok": True}


# --------------------------------------------------------------------------
# Network
# --------------------------------------------------------------------------
@api.get("/network/snapshot")
def network_snapshot():
    return services.build_snapshot()


@api.get("/network/history")
def network_history(minutes: int = 60, points: int = 120, db: Session = Depends(get_db)):
    minutes = max(1, min(minutes, 60 * 24 * 30))
    since = utcnow() - timedelta(minutes=minutes)
    rows = (
        db.query(TrafficSample)
        .filter(TrafficSample.ts >= since)
        .order_by(TrafficSample.ts.asc())
        .all()
    )
    if len(rows) > points:
        step = max(1, len(rows) // points)
        rows = rows[::step]
    return {
        "minutes": minutes,
        "samples": [
            {
                "ts": services.iso(r.ts),
                "download_mbps": r.download_mbps,
                "upload_mbps": r.upload_mbps,
                "latency_ms": r.latency_ms,
                "packet_loss": r.packet_loss,
                "online": r.online,
            }
            for r in rows
        ],
    }


@api.post("/network/speedtest")
async def run_speedtest():
    result = await services.run_speed_test()
    return result


@api.get("/network/speedtests")
def speedtests(limit: int = 20, db: Session = Depends(get_db)):
    rows = db.query(SpeedTest).order_by(SpeedTest.ts.desc()).limit(min(limit, 100)).all()
    return [
        {
            "id": r.id,
            "ts": services.iso(r.ts),
            "download_mbps": r.download_mbps,
            "upload_mbps": r.upload_mbps,
            "latency_ms": r.latency_ms,
            "jitter_ms": r.jitter_ms,
            "source": r.source,
            "error": r.error,
        }
        for r in rows
    ]


@api.get("/system/info")
def system_info(db: Session = Depends(get_db)):
    cfg = services.get_router_config(db)
    host_ip, subnet = collector.host_ip_and_subnet()
    return {
        "app": "NetMind AI",
        "version": VERSION,
        "os": f"{platform.system()} {platform.release()}",
        "hostname": socket.gethostname(),
        "host_ip": host_ip,
        "subnet": subnet,
        "gateway": collector.default_gateway(),
        "wifi": collector.wifi_status(),
        "started_at": services.iso(STARTED),
        "router": services.router_public(cfg),
        "auth_required": users_exist(),
        "platforms": {
            "local": "Monitor this computer and discover LAN devices. No router control.",
            "openwrt": "OpenWrt 21+ ubus JSON-RPC. Blocking via firewall. Limits need the QoS helper script.",
            "mikrotik": "RouterOS 7 REST API. Blocking via filter rule, limits via simple queues.",
            "unifi": "UniFi Network controller API key. Blocking via stamgr, limits via bandwidth profile.",
        },
    }


# --------------------------------------------------------------------------
# Router
# --------------------------------------------------------------------------
class RouterPayload(BaseModel):
    platform: str | None = None
    host: str | None = None
    port: int | None = None
    use_tls: bool | None = None
    verify_tls: bool | None = None
    username: str | None = None
    password: str | None = None
    api_token: str | None = None
    site: str | None = None
    ssid: str | None = None
    enabled: bool | None = None


def _status_from_result(cfg: RouterConfig, result: dict[str, Any]) -> str:
    if not result.get("ok"):
        return result.get("status", "error")
    return "limited" if cfg.platform == "local" else "connected"


def _apply_router_payload(cfg: RouterConfig, body: RouterPayload) -> None:
    if body.platform is not None:
        if body.platform not in routers.PLATFORMS:
            raise HTTPException(400, f"Unknown platform '{body.platform}'")
        cfg.platform = body.platform
    if body.host is not None:
        cfg.host = body.host.strip()
    if body.port is not None:
        cfg.port = int(body.port)
    if body.use_tls is not None:
        cfg.use_tls = body.use_tls
    if body.verify_tls is not None:
        cfg.verify_tls = body.verify_tls
    if body.username is not None:
        cfg.username = body.username.strip()
    if body.password:
        cfg.password_enc = encrypt(body.password)
    if body.api_token:
        cfg.api_token_enc = encrypt(body.api_token)
    if body.site is not None:
        cfg.site = body.site.strip() or "default"
    if body.ssid is not None:
        cfg.ssid = body.ssid.strip()
    if body.enabled is not None:
        cfg.enabled = body.enabled


@api.get("/router")
def get_router(db: Session = Depends(get_db)):
    cfg = services.get_router_config(db)
    return services.router_public(cfg)


@api.get("/router/platforms")
def router_platforms():
    return [
        {
            "id": "openwrt",
            "label": "OpenWrt",
            "default_port": 80,
            "fields": ["host", "username", "password"],
            "capabilities": routers.build_adapter(RouterConfig(platform="openwrt")).capabilities(),
            "notes": "Needs ubus HTTP access. Blocking uses uci firewall rules. QoS limits need agent/openwrt/netmind-qos.sh installed on the router.",
        },
        {
            "id": "mikrotik",
            "label": "MikroTik RouterOS 7",
            "default_port": 443,
            "fields": ["host", "username", "password"],
            "capabilities": routers.build_adapter(RouterConfig(platform="mikrotik")).capabilities(),
            "notes": "Enable the www-ssl service and use a user with read/write policy. TLS certificate check can be disabled for self-signed routers.",
        },
        {
            "id": "unifi",
            "label": "UniFi Network",
            "default_port": 443,
            "fields": ["host", "port", "api_token", "site"],
            "capabilities": routers.build_adapter(RouterConfig(platform="unifi")).capabilities(),
            "notes": "Use a local API key from the UniFi OS console. Per-device traffic is available on this platform.",
        },
        {
            "id": "local",
            "label": "Local agent only",
            "default_port": 0,
            "fields": [],
            "capabilities": routers.build_adapter(RouterConfig(platform="local")).capabilities(),
            "notes": "No router API. Devices are discovered with ARP and ICMP; only this computer's traffic is measured.",
        },
    ]


@api.put("/router")
async def save_router(body: RouterPayload, db: Session = Depends(get_db)):
    cfg = services.get_router_config(db)
    _apply_router_payload(cfg, body)
    db.commit()
    result = await services.test_router(cfg)
    cfg.last_checked = utcnow()
    cfg.status = _status_from_result(cfg, result)
    cfg.last_error = "" if result.get("ok") else str(result.get("message", ""))
    if result.get("capabilities"):
        cfg.capabilities = json.dumps(result["capabilities"])
    db.commit()
    services.add_alert(
        "info" if result.get("ok") else "warning",
        "router",
        "Router configuration changed",
        f"{cfg.platform} at {cfg.host}: {result.get('message', '')}",
    )
    return {"router": services.router_public(cfg), "test": result}


@api.post("/router/test")
async def test_router(body: RouterPayload | None = None, db: Session = Depends(get_db)):
    cfg = services.get_router_config(db)
    if body:
        _apply_router_payload(cfg, body)
    result = await services.test_router(cfg)
    cfg.last_checked = utcnow()
    cfg.status = _status_from_result(cfg, result)
    cfg.last_error = "" if result.get("ok") else str(result.get("message", ""))
    if result.get("capabilities"):
        cfg.capabilities = json.dumps(result["capabilities"])
    db.commit()
    return {"router": services.router_public(cfg), "test": result}


@api.post("/router/discover")
async def router_discover(db: Session = Depends(get_db)):
    """Fetch clients directly from the configured router."""
    cfg = services.get_router_config(db)
    adapter = routers.active_adapter(cfg)
    if not adapter.capabilities().get("device_discovery") or cfg.platform == "local":
        return {
            "ok": False,
            "message": "The active integration does not expose a client list. Use Refresh devices (ARP/ICMP discovery).",
            "clients": [],
        }
    try:
        clients = await adapter.list_clients()
    except routers.RouterError as exc:
        return {"ok": False, "message": str(exc), "clients": []}
    return {"ok": True, "clients": clients}


# --------------------------------------------------------------------------
# Devices
# --------------------------------------------------------------------------
def _get_device(db, device_id: int) -> Device:
    device = db.get(Device, device_id)
    if not device:
        raise HTTPException(404, "Device not found")
    return device


@api.get("/devices")
def list_devices(db: Session = Depends(get_db)):
    devices = db.query(Device).order_by(Device.online.desc(), Device.name.asc()).all()
    now = utcnow()
    out = []
    for d in devices:
        data = services._device_dict(d)
        latest = (
            db.query(DeviceTraffic)
            .filter(DeviceTraffic.device_id == d.id, DeviceTraffic.ts >= now - timedelta(minutes=2))
            .order_by(DeviceTraffic.ts.desc())
            .first()
        )
        data["rx_mbps"] = latest.rx_mbps if latest else None
        data["tx_mbps"] = latest.tx_mbps if latest else None
        out.append(data)
    return out


@api.post("/devices/refresh")
async def refresh_devices(sweep: bool = True):
    devices = await services.sync_devices(full_sweep=sweep)
    return {"ok": True, "count": len(devices), "devices": devices}


@api.get("/devices/{device_id}")
def get_device(device_id: int, db: Session = Depends(get_db)):
    device = _get_device(db, device_id)
    data = services._device_dict(device)
    data["rules"] = [
        {
            "id": r.id,
            "name": r.name,
            "kind": r.kind,
            "enabled": r.enabled,
            "params": json.loads(r.params or "{}"),
            "last_result": r.last_result,
        }
        for r in db.query(Rule).filter(Rule.target_mac == device.mac).all()
    ]
    return data


@api.get("/devices/{device_id}/traffic")
def device_traffic(device_id: int, minutes: int = 60, db: Session = Depends(get_db)):
    device = _get_device(db, device_id)
    since = utcnow() - timedelta(minutes=max(1, min(minutes, 60 * 24 * 7)))
    rows = (
        db.query(DeviceTraffic)
        .filter(DeviceTraffic.device_id == device.id, DeviceTraffic.ts >= since)
        .order_by(DeviceTraffic.ts.asc())
        .all()
    )
    return {
        "device_id": device.id,
        "available": bool(rows),
        "source": "router counters" if rows else "unavailable",
        "samples": [
            {"ts": services.iso(r.ts), "rx_mbps": r.rx_mbps, "tx_mbps": r.tx_mbps} for r in rows
        ],
    }


class DeviceAction(BaseModel):
    action: str
    params: dict[str, Any] = Field(default_factory=dict)


@api.post("/devices/{device_id}/action")
async def device_action(device_id: int, body: DeviceAction, db: Session = Depends(get_db)):
    device = _get_device(db, device_id)
    try:
        result = await services.control_device(db, device, body.action, body.params, actor="user")
    except services.ControlError as exc:
        raise HTTPException(400, str(exc))
    db.commit()
    await services.rt.broadcast(
        {"type": "device_updated", "device": services._device_dict(device), "ts": services.iso(utcnow())}
    )
    return {"result": result, "device": services._device_dict(device)}


# --------------------------------------------------------------------------
# Bandwidth
# --------------------------------------------------------------------------
@api.get("/bandwidth/overview")
def bandwidth_overview(db: Session = Depends(get_db)):
    devices = db.query(Device).all()
    day = services.usage_totals(db, 1)
    week = services.usage_totals(db, 7)
    month = services.usage_totals(db, 30)
    today = utcnow().strftime("%Y-%m-%d")
    usage_rows = db.query(DailyUsage).filter(DailyUsage.day == today).all()
    per_device = {r.device_id: {"rx_bytes": r.rx_bytes, "tx_bytes": r.tx_bytes} for r in usage_rows}
    per_device_history = (
        db.query(DailyUsage.day, func.sum(DailyUsage.rx_bytes + DailyUsage.tx_bytes))
        .filter(DailyUsage.day >= (utcnow() - timedelta(days=30)).strftime("%Y-%m-%d"))
        .group_by(DailyUsage.day)
        .order_by(DailyUsage.day.asc())
        .all()
    )
    traffic = (
        db.query(DeviceTraffic)
        .filter(DeviceTraffic.ts >= utcnow() - timedelta(hours=1))
        .order_by(DeviceTraffic.ts.asc())
        .all()
    )
    device_by_id = {d.id: d for d in devices}
    series: dict[str, list[dict[str, Any]]] = {}
    for row in traffic:
        d = device_by_id.get(row.device_id)
        if not d:
            continue
        series.setdefault(d.name or d.mac, []).append(
            {"ts": services.iso(row.ts), "rx_mbps": row.rx_mbps, "tx_mbps": row.tx_mbps}
        )
    return {
        "usage": {"today": day, "week": week, "month": month},
        "daily": [{"day": day_str, "bytes": total or 0} for day_str, total in per_device_history],
        "devices": [
            {
                "id": d.id,
                "name": d.name or d.mac,
                "mac": d.mac,
                "ip": d.ip,
                "online": d.online,
                "trusted": d.trusted,
                "priority": d.priority,
                "dl_limit_mbps": d.dl_limit_mbps,
                "ul_limit_mbps": d.ul_limit_mbps,
                "limit_enforced": d.limit_enforced,
                **per_device.get(d.id, {"rx_bytes": 0, "tx_bytes": 0}),
                "total_bytes": per_device.get(d.id, {}).get("rx_bytes", 0)
                + per_device.get(d.id, {}).get("tx_bytes", 0),
            }
            for d in devices
        ],
        "series": series,
        "series_available": bool(series),
    }


@api.get("/bandwidth/usage")
def bandwidth_usage(days: int = 14, db: Session = Depends(get_db)):
    since = (utcnow() - timedelta(days=max(1, min(days, 365)) - 1)).strftime("%Y-%m-%d")
    rows = (
        db.query(DailyUsage, Device)
        .join(Device, Device.id == DailyUsage.device_id)
        .filter(DailyUsage.day >= since)
        .all()
    )
    out: dict[str, Any] = {}
    for usage, device in rows:
        entry = out.setdefault(device.mac, {"name": device.name or device.mac, "mac": device.mac, "days": {}})
        entry["days"][usage.day] = {"rx_bytes": usage.rx_bytes, "tx_bytes": usage.tx_bytes}
    return {"days": days, "devices": list(out.values())}


# --------------------------------------------------------------------------
# Rules and schedules
# --------------------------------------------------------------------------
class RulePayload(BaseModel):
    name: str = ""
    kind: str  # limit | priority | block
    target_mac: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


@api.get("/rules")
def list_rules(db: Session = Depends(get_db)):
    rows = db.query(Rule).order_by(Rule.created_at.desc()).all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "kind": r.kind,
            "target_mac": r.target_mac,
            "params": json.loads(r.params or "{}"),
            "enabled": r.enabled,
            "created_by": r.created_by,
            "last_applied": services.iso(r.last_applied),
            "last_result": r.last_result,
            "created_at": services.iso(r.created_at),
        }
        for r in rows
    ]


@api.post("/rules")
async def create_rule(body: RulePayload, db: Session = Depends(get_db)):
    if body.kind not in ("limit", "priority", "block"):
        raise HTTPException(400, "kind must be limit, priority or block")
    if body.target_mac and not db.query(Device).filter(Device.mac == body.target_mac).first():
        raise HTTPException(404, "Device not found")
    rule = Rule(
        name=body.name or f"{body.kind} rule",
        kind=body.kind,
        target_mac=body.target_mac,
        params=json.dumps(body.params),
        enabled=body.enabled,
        created_by="user",
    )
    db.add(rule)
    db.flush()
    device = db.query(Device).filter(Device.mac == body.target_mac).first()
    result = None
    if device and body.enabled:
        try:
            if body.kind == "limit":
                result = await services.control_device(db, device, "limits", body.params, actor="user")
            elif body.kind == "priority":
                result = await services.control_device(
                    db, device, "priority", {"priority": body.params.get("priority", "normal")}, actor="user"
                )
            elif body.kind == "block":
                result = await services.control_device(db, device, "block", {}, actor="user")
            rule.last_applied = utcnow()
            rule.last_result = result.get("message", "")
        except services.ControlError as exc:
            rule.last_result = str(exc)
    db.commit()
    return {
        "id": rule.id,
        "enforced": bool(result and result.get("enforced")),
        "message": result.get("message") if result else "Rule saved",
        "result": result,
    }


@api.patch("/rules/{rule_id}")
def update_rule(rule_id: int, body: dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    rule = db.get(Rule, rule_id)
    if not rule:
        raise HTTPException(404, "Rule not found")
    if "enabled" in body:
        rule.enabled = bool(body["enabled"])
    if "name" in body:
        rule.name = str(body["name"])[:120]
    if "params" in body:
        rule.params = json.dumps(body["params"])
    return {"ok": True}


@api.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, db: Session = Depends(get_db)):
    rule = db.get(Rule, rule_id)
    if not rule:
        raise HTTPException(404, "Rule not found")
    db.delete(rule)
    return {"ok": True}


class SchedulePayload(BaseModel):
    name: str = ""
    target_mac: str = ""
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    start_time: str = "23:00"
    end_time: str = "07:00"
    days: list[int] = Field(default_factory=lambda: list(range(7)))
    enabled: bool = True


@api.get("/schedules")
def list_schedules(db: Session = Depends(get_db)):
    rows = db.query(Schedule).order_by(Schedule.created_at.desc()).all()
    return [
        {
            "id": s.id,
            "name": s.name,
            "target_mac": s.target_mac,
            "action": s.action,
            "params": json.loads(s.params or "{}"),
            "start_time": s.start_time,
            "end_time": s.end_time,
            "days": [int(x) for x in s.days.split(",") if x.strip().isdigit()],
            "enabled": s.enabled,
            "last_state": s.last_state,
            "last_run": services.iso(s.last_run),
            "created_by": s.created_by,
        }
        for s in rows
    ]


@api.post("/schedules")
def create_schedule(body: SchedulePayload, db: Session = Depends(get_db)):
    if body.action not in ("pause", "resume", "block", "unblock", "limit", "priority"):
        raise HTTPException(400, "Unsupported action")
    if not body.target_mac:
        raise HTTPException(400, "target_mac is required")
    if not db.query(Device).filter(Device.mac == body.target_mac).first():
        raise HTTPException(404, "Device not found")
    schedule = Schedule(
        name=body.name or f"{body.action} schedule",
        target_mac=body.target_mac,
        action=body.action,
        params=json.dumps(body.params),
        start_time=body.start_time,
        end_time=body.end_time,
        days=",".join(str(d) for d in body.days),
        enabled=body.enabled,
        created_by="user",
    )
    db.add(schedule)
    db.flush()
    return {"id": schedule.id, "ok": True}


@api.patch("/schedules/{schedule_id}")
def update_schedule(schedule_id: int, body: dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    schedule = db.get(Schedule, schedule_id)
    if not schedule:
        raise HTTPException(404, "Schedule not found")
    for field in ("name", "start_time", "end_time", "action", "target_mac"):
        if field in body:
            setattr(schedule, field, body[field])
    if "days" in body:
        schedule.days = ",".join(str(int(d)) for d in body["days"])
    if "params" in body:
        schedule.params = json.dumps(body["params"])
    if "enabled" in body:
        schedule.enabled = bool(body["enabled"])
        if not schedule.enabled:
            schedule.last_state = ""
    return {"ok": True}


@api.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: int, db: Session = Depends(get_db)):
    schedule = db.get(Schedule, schedule_id)
    if not schedule:
        raise HTTPException(404, "Schedule not found")
    db.delete(schedule)
    return {"ok": True}


@api.post("/schedules/{schedule_id}/run")
async def run_schedule_now(schedule_id: int, db: Session = Depends(get_db)):
    schedule = db.get(Schedule, schedule_id)
    if not schedule:
        raise HTTPException(404, "Schedule not found")
    result = await automation.run_schedule_action(schedule, schedule.action, db)
    schedule.last_run = utcnow()
    schedule.last_state = "entered"
    db.commit()
    return {"ok": result.get("ok", False), "message": result.get("message", "")}


# --------------------------------------------------------------------------
# Alerts
# --------------------------------------------------------------------------
@api.get("/alerts")
def list_alerts(limit: int = 100, severity: str | None = None, db: Session = Depends(get_db)):
    q = db.query(Alert).order_by(Alert.ts.desc())
    if severity:
        q = q.filter(Alert.severity == severity)
    rows = q.limit(min(limit, 500)).all()
    return [
        {
            "id": a.id,
            "ts": services.iso(a.ts),
            "severity": a.severity,
            "category": a.category,
            "title": a.title,
            "message": a.message,
            "device_mac": a.device_mac,
            "acknowledged": a.acknowledged,
        }
        for a in rows
    ]


@api.post("/alerts/{alert_id}/ack")
def ack_alert(alert_id: int, db: Session = Depends(get_db)):
    alert = db.get(Alert, alert_id)
    if not alert:
        raise HTTPException(404, "Alert not found")
    alert.acknowledged = True
    return {"ok": True}


@api.post("/alerts/ack-all")
def ack_all(db: Session = Depends(get_db)):
    db.query(Alert).filter(Alert.acknowledged.is_(False)).update({"acknowledged": True})
    return {"ok": True}


@api.delete("/alerts/{alert_id}")
def delete_alert(alert_id: int, db: Session = Depends(get_db)):
    alert = db.get(Alert, alert_id)
    if alert:
        db.delete(alert)
    return {"ok": True}


# --------------------------------------------------------------------------
# AI
# --------------------------------------------------------------------------
class ChatPayload(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None


@api.get("/ai/status")
def ai_status(db: Session = Depends(get_db)):
    settings = settings_store.get_all()
    return {
        "provider": settings.get("ai_provider"),
        "configured": bool(settings.get("ai_api_key_enc")) or settings.get("ai_provider") == "ollama",
        "model": settings.get("ai_model"),
        "mode": settings.get("management_mode"),
        "pending_actions": db.query(AIAction).filter(AIAction.status == "proposed").count(),
        "tools": [t["name"] for t in ai.TOOLS],
        "rules": [
            "AI cannot invent statistics.",
            "AI marks assumptions.",
            "AI proposals need your approval.",
            "AI cannot execute actions in Manual mode.",
        ],
    }


@api.post("/ai/chat")
async def ai_chat(body: ChatPayload, db: Session = Depends(get_db)):
    result = await ai.chat(db, body.message, body.conversation_id)
    db.commit()
    return result


@api.get("/ai/conversations")
def list_conversations(db: Session = Depends(get_db)):
    rows = db.query(Conversation).order_by(Conversation.created_at.desc()).limit(50).all()
    return [{"id": c.id, "title": c.title, "created_at": services.iso(c.created_at)} for c in rows]


@api.get("/ai/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(404, "Conversation not found")
    messages = (
        db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.asc()).all()
    )
    return {
        "id": conv.id,
        "title": conv.title,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "ts": services.iso(m.ts),
                "meta": json.loads(m.meta or "{}"),
            }
            for m in messages
        ],
    }


@api.delete("/ai/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if conv:
        db.query(Message).filter(Message.conversation_id == conv.id).delete()
        db.delete(conv)
    return {"ok": True}


@api.get("/ai/actions")
def list_actions(status: str | None = None, limit: int = 100, db: Session = Depends(get_db)):
    q = db.query(AIAction).order_by(AIAction.ts.desc())
    if status:
        q = q.filter(AIAction.status == status)
    rows = q.limit(min(limit, 300)).all()
    return [
        {
            "id": a.id,
            "ts": services.iso(a.ts),
            "tool": a.tool,
            "args": json.loads(a.args or "{}"),
            "rationale": a.rationale,
            "status": a.status,
            "result": a.result,
            "source": a.source,
            "conversation_id": a.conversation_id,
        }
        for a in rows
    ]


@api.post("/ai/actions/{action_id}/approve")
async def approve_action(action_id: int, db: Session = Depends(get_db)):
    result = await ai.execute_action(db, action_id)
    db.commit()
    return result


@api.post("/ai/actions/{action_id}/reject")
def reject_action(action_id: int, db: Session = Depends(get_db)):
    action = db.get(AIAction, action_id)
    if not action:
        raise HTTPException(404, "Action not found")
    if action.status != "proposed":
        raise HTTPException(400, f"Action is already {action.status}")
    action.status = "rejected"
    action.result = "Rejected by the user"
    return {"ok": True}


# --------------------------------------------------------------------------
# Settings, backup, auth management
# --------------------------------------------------------------------------
class SettingsPayload(BaseModel):
    management_mode: str | None = None
    alert_new_device: bool | None = None
    alert_bandwidth_threshold_mbps: float | None = None
    alert_router_offline: bool | None = None
    notify_paused: bool | None = None
    theme: str | None = None
    monitoring_interval: float | None = None
    discovery_interval: float | None = None
    ai_provider: str | None = None
    ai_base_url: str | None = None
    ai_model: str | None = None
    ai_api_key: str | None = None
    ai_temperature: float | None = None
    speed_test_auto: bool | None = None
    allow_ai_auto_apply: bool | None = None


@api.get("/settings")
def get_settings():
    return settings_store.public_settings()


@api.put("/settings")
def update_settings(body: SettingsPayload):
    data = body.model_dump(exclude_none=True)
    key = data.pop("ai_api_key", None)
    if key is not None:
        settings_store.set_many({"ai_api_key_enc": encrypt(key.strip())})
    if data.get("management_mode") and data["management_mode"] not in ("manual", "assist"):
        raise HTTPException(400, "management_mode must be manual or assist")
    if data:
        settings_store.set_many(data)
    return settings_store.public_settings()


@api.post("/settings/password")
def change_password(body: Credentials, request: Request, db: Session = Depends(get_db)):
    username = require_auth(request)
    user = db.query(User).filter(User.username == body.username).first()
    if user and user.username != username:
        raise HTTPException(400, "Username already exists")
    if not user:
        user = User(username=body.username)
        db.add(user)
    salt, digest = hash_password(body.password)
    user.salt, user.password_hash = salt, digest
    db.commit()
    return {"ok": True}


@api.get("/settings/backup")
def backup(db: Session = Depends(get_db)):
    def rows(model):
        return [
            {c.name: getattr(r, c.name) for c in model.__table__.columns}
            for r in db.query(model).all()
        ]

    payload = {
        "app": "NetMind AI",
        "version": VERSION,
        "exported_at": services.iso(utcnow()),
        "devices": rows(Device),
        "rules": rows(Rule),
        "schedules": rows(Schedule),
        "settings": rows(Setting),
        "router": rows(RouterConfig),
        "alerts": rows(Alert),
    }
    # Never export password hashes, session tokens, or encrypted credentials.
    for r in payload["router"]:
        r.pop("password_enc", None)
        r.pop("api_token_enc", None)
    for r in payload["settings"]:
        if r["key"] == "ai_api_key_enc":
            r["value"] = '""'
    return payload


@api.post("/settings/restore")
def restore(payload: dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    if payload.get("app") != "NetMind AI":
        raise HTTPException(400, "This file is not a NetMind AI backup")
    restored = {"devices": 0, "rules": 0, "schedules": 0}
    for item in payload.get("devices", []):
        mac = item.get("mac")
        if not mac:
            continue
        existing = db.query(Device).filter(Device.mac == mac).first()
        if existing:
            existing.name = item.get("name", existing.name)
            existing.trusted = bool(item.get("trusted", existing.trusted))
        else:
            db.add(
                Device(
                    mac=mac,
                    ip=item.get("ip", ""),
                    hostname=item.get("hostname", ""),
                    name=item.get("name", ""),
                    vendor=item.get("vendor", ""),
                    device_type=item.get("device_type", "unknown"),
                    trusted=bool(item.get("trusted", False)),
                )
            )
        restored["devices"] += 1
    for rule in payload.get("rules", []):
        db.add(
            Rule(
                name=rule.get("name", ""),
                kind=rule.get("kind", "limit"),
                target_mac=rule.get("target_mac", ""),
                params=rule.get("params", "{}"),
                enabled=bool(rule.get("enabled", True)),
                created_by="restore",
            )
        )
        restored["rules"] += 1
    for schedule in payload.get("schedules", []):
        db.add(
            Schedule(
                name=schedule.get("name", ""),
                target_mac=schedule.get("target_mac", ""),
                action=schedule.get("action", "pause"),
                params=schedule.get("params", "{}"),
                start_time=schedule.get("start_time", "23:00"),
                end_time=schedule.get("end_time", "07:00"),
                days=schedule.get("days", "0,1,2,3,4,5,6"),
                enabled=bool(schedule.get("enabled", True)),
                created_by="restore",
            )
        )
        restored["schedules"] += 1
    return {"ok": True, "restored": restored}



# --------------------------------------------------------------------------
# WebSocket
# --------------------------------------------------------------------------
async def websocket_endpoint(ws: WebSocket, token: str = "") -> None:
    if users_exist():
        valid = False
        if token:
            from .db import SessionLocal as _SessionLocal

            with _SessionLocal() as s:
                row = s.query(SessionToken).filter(SessionToken.token == token).first()
                valid = bool(row and row.expires_at > utcnow())
        if not valid:
            await ws.close(code=4401)
            return
    await ws.accept()
    services.rt.clients.add(ws)
    try:
        await ws.send_text(json.dumps(services.build_snapshot(), default=str))
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        services.rt.clients.discard(ws)
