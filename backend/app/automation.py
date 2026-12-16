"""Automation engine: weekly schedules and persistent management rules."""

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any

from . import services
from .config import AUTOMATION_INTERVAL
from .db import SessionLocal, session_scope
from .models import Device, Rule, Schedule, utcnow

log = logging.getLogger("netmind.automation")

INVERSE = {
    "pause": "resume",
    "block": "unblock",
    "limit": "clear_limits",
    "priority": "clear_priority",
}


def parse_days(days: str) -> set[int]:
    out: set[int] = set()
    for part in (days or "").split(","):
        part = part.strip()
        if part.isdigit() and 0 <= int(part) <= 6:
            out.add(int(part))
    return out


def _minutes(hhmm: str) -> int | None:
    try:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)
    except (ValueError, AttributeError):
        return None


def window_active(now: datetime, start: str, end: str, days: str) -> bool:
    start_m, end_m = _minutes(start), _minutes(end)
    if start_m is None or end_m is None:
        return False
    active_days = parse_days(days) or set(range(7))
    now_m = now.hour * 60 + now.minute
    today = now.weekday()
    if start_m == end_m:
        return False
    if start_m < end_m:
        return today in active_days and start_m <= now_m < end_m
    # Window crosses midnight: evening part belongs to "today", morning to previous day.
    if now_m >= start_m:
        return today in active_days
    return (today - 1) % 7 in active_days


def _apply_params(schedule: Schedule) -> dict[str, Any]:
    try:
        return json.loads(schedule.params or "{}")
    except ValueError:
        return {}


async def run_schedule_action(schedule: Schedule, action: str, db) -> dict[str, Any]:
    if not schedule.target_mac:
        return {"ok": False, "message": "Schedule has no device"}
    device = db.query(Device).filter(Device.mac == schedule.target_mac).first()
    if not device:
        return {"ok": False, "message": f"Device {schedule.target_mac} not found"}
    params = _apply_params(schedule)
    if action == "clear_limits":
        action, params = "limits", {"dl_limit_mbps": None, "ul_limit_mbps": None}
    elif action == "clear_priority":
        action, params = "priority", {"priority": "normal"}
    elif action == "resume":
        action = "resume"
    try:
        return await services.control_device(db, device, action, params, actor="automation")
    except services.ControlError as exc:
        return {"ok": False, "message": str(exc)}


async def schedule_tick() -> None:
    now = datetime.now()  # schedules use the local time of the agent host
    stamp = utcnow()
    with session_scope() as db:
        schedules = db.query(Schedule).filter(Schedule.enabled.is_(True)).all()
        for schedule in schedules:
            active = window_active(now, schedule.start_time, schedule.end_time, schedule.days)
            if active and schedule.last_state != "entered":
                result = await run_schedule_action(schedule, schedule.action, db)
                schedule.last_state = "entered"
                schedule.last_run = stamp
                services.add_alert(
                    "info" if result.get("ok") else "warning",
                    "automation",
                    f"Schedule started: {schedule.name}",
                    result.get("message", ""),
                    schedule.target_mac,
                )
            elif not active and schedule.last_state == "entered":
                inverse = INVERSE.get(schedule.action)
                if inverse:
                    result = await run_schedule_action(schedule, inverse, db)
                    services.add_alert(
                        "info" if result.get("ok") else "warning",
                        "automation",
                        f"Schedule ended: {schedule.name}",
                        result.get("message", ""),
                        schedule.target_mac,
                    )
                schedule.last_state = "left"
                schedule.last_run = stamp


async def rule_tick() -> None:
    now = utcnow()
    with session_scope() as db:
        rules = db.query(Rule).filter(Rule.enabled.is_(True)).all()
        for rule in rules:
            if rule.last_applied and now - rule.last_applied < timedelta(minutes=10):
                continue
            try:
                params = json.loads(rule.params or "{}")
            except ValueError:
                params = {}
            device = None
            if rule.target_mac:
                device = db.query(Device).filter(Device.mac == rule.target_mac).first()
            if rule.kind in ("limit", "priority") and not device:
                rule.last_result = "target device not found"
                continue
            try:
                if rule.kind == "limit":
                    result = await services.control_device(db, device, "limits", params, actor="automation")
                elif rule.kind == "priority":
                    result = await services.control_device(db, device, "priority", params, actor="automation")
                elif rule.kind == "block":
                    result = await services.control_device(db, device, "block", params, actor="automation")
                else:
                    continue
                rule.last_result = result.get("message", "")
                rule.last_applied = now
            except Exception as exc:  # keep the engine alive and report the failure
                log.exception("rule application failed")
                rule.last_result = str(exc)
                services.add_alert("warning", "automation", "Automation rule failed", str(exc))


async def automation_loop() -> None:
    while True:
        try:
            await schedule_tick()
            await rule_tick()
        except Exception:
            log.exception("automation loop failed")
        await asyncio.sleep(AUTOMATION_INTERVAL)
