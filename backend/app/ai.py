"""NetMind AI Assistant.

The model gets a compact JSON snapshot of measured network facts and a fixed
tool set. Read tools run immediately. Every write tool creates a pending action
that needs explicit approval from the user, and can only run in AI Assist mode.
A deterministic rule engine answers the main questions when no LLM key is set.
"""

import json
import logging
import re
from typing import Any

import httpx

from . import services, settings_store
from .db import SessionLocal
from .models import AIAction, Conversation, Device, Message, Schedule, utcnow
from .security import decrypt

log = logging.getLogger("netmind.ai")

SYSTEM_PROMPT = """You are NetMind AI Assistant, embedded in the user's NetMind AI home network manager.
You can read measured network facts through tools. Follow these rules without exception:
1. Never invent statistics. Only quote values returned by tools. If a value is null ("unknown"), say it is not measurable with the current router setup.
2. Clearly separate DETECTED FACTS from ASSUMPTIONS. Start assumptions with "Assumption:".
3. Explain why you recommend an action.
4. All actions are proposals. The backend requires the user's explicit approval; never claim an action is done.
5. Never change router passwords, DNS, firewall configuration, or Wi-Fi settings. Never disconnect the user's computer or the router.
6. Do not call a device malicious because it is unfamiliar. Say "unknown device" and suggest marking it trusted after the user checks it.
7. Keep answers short, use simple English, and include numbers with units.
8. Device tools accept the device name, IP, MAC or database id. Use the exact identifiers from the snapshot.
"""

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_network_summary",
        "description": "Current measured network state, router capabilities, alerts and all devices.",
        "parameters": {"type": "object", "properties": {}, "required": []},
        "write": False,
    },
    {
        "name": "get_usage",
        "description": "Internet usage totals from router counters for today, week or month.",
        "parameters": {
            "type": "object",
            "properties": {"period": {"type": "string", "enum": ["today", "week", "month"]}},
            "required": ["period"],
        },
        "write": False,
    },
    {
        "name": "get_alerts",
        "description": "Recent security and network alerts.",
        "parameters": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 50}},
            "required": [],
        },
        "write": False,
    },
    {
        "name": "get_device",
        "description": "Details for one device, searched by name, IP, MAC or id.",
        "parameters": {
            "type": "object",
            "properties": {"identifier": {"type": "string"}},
            "required": ["identifier"],
        },
        "write": False,
    },
    {
        "name": "block_device",
        "description": "PROPOSAL: block a device from the network (router enforcement).",
        "parameters": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["identifier", "reason"],
        },
        "write": True,
    },
    {
        "name": "unblock_device",
        "description": "PROPOSAL: remove a block from a device.",
        "parameters": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["identifier", "reason"],
        },
        "write": True,
    },
    {
        "name": "pause_device",
        "description": "PROPOSAL: pause internet access for a device.",
        "parameters": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["identifier", "reason"],
        },
        "write": True,
    },
    {
        "name": "set_speed_limit",
        "description": "PROPOSAL: set maximum download and upload speed for a device in Mbps. Omit a side to leave it unlimited.",
        "parameters": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string"},
                "download_mbps": {"type": "number"},
                "upload_mbps": {"type": "number"},
                "reason": {"type": "string"},
            },
            "required": ["identifier", "reason"],
        },
        "write": True,
    },
    {
        "name": "set_priority",
        "description": "PROPOSAL: set device priority (low, normal, high).",
        "parameters": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string"},
                "priority": {"type": "string", "enum": ["low", "normal", "high"]},
                "reason": {"type": "string"},
            },
            "required": ["identifier", "priority", "reason"],
        },
        "write": True,
    },
    {
        "name": "create_schedule",
        "description": "PROPOSAL: create a weekly schedule that pauses/resumes a device or applies limits.",
        "parameters": {
            "type": "object",
            "properties": {
                "identifier": {"type": "string"},
                "name": {"type": "string"},
                "action": {"type": "string", "enum": ["pause", "block", "limit", "priority"]},
                "start_time": {"type": "string", "description": "HH:MM 24h"},
                "end_time": {"type": "string", "description": "HH:MM 24h"},
                "days": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 6}},
                "params": {"type": "object"},
                "reason": {"type": "string"},
            },
            "required": ["identifier", "name", "action", "start_time", "end_time", "reason"],
        },
        "write": True,
    },
]

TOOL_MAP = {t["name"]: t for t in TOOLS}
WRITE_TOOLS = {t["name"] for t in TOOLS if t["write"]}


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def find_device(db, identifier: str | int | None) -> Device | None:
    if identifier is None:
        return None
    ident = str(identifier).strip().lower()
    if not ident:
        return None
    devices = db.query(Device).all()
    for d in devices:
        if ident in (d.mac.lower(), d.ip, str(d.id)):
            return d
    scored: list[tuple[int, Device]] = []
    words = {w for w in re.findall(r"[a-z0-9]+", ident) if len(w) > 1 and w not in {"the", "my", "device"}}
    for d in devices:
        haystack = " ".join(filter(None, [d.name, d.hostname, d.vendor, d.device_type, d.mac])).lower()
        score = 0
        if ident in haystack:
            score += 5
        score += sum(1 for w in words if w in haystack)
        if score:
            scored.append((score, d))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1] if scored else None


def device_brief(d: Device) -> dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name or d.hostname or d.mac,
        "mac": d.mac,
        "ip": d.ip,
        "type": d.device_type,
        "vendor": d.vendor,
        "online": d.online,
        "trusted": d.trusted,
        "blocked": d.blocked,
        "priority": d.priority,
        "dl_limit_mbps": d.dl_limit_mbps,
        "ul_limit_mbps": d.ul_limit_mbps,
        "limit_enforced": d.limit_enforced,
        "rx_bytes": d.rx_bytes,
        "tx_bytes": d.tx_bytes,
    }


def _summary(db) -> dict[str, Any]:
    return services.network_summary(db)


def propose(db, conversation_id: int | None, tool: str, args: dict[str, Any], rationale: str) -> AIAction:
    action = AIAction(
        conversation_id=conversation_id,
        tool=tool,
        args=json.dumps(args),
        rationale=rationale,
        status="proposed",
        source="ai",
    )
    db.add(action)
    db.flush()
    return action


async def read_tool(db, name: str, args: dict[str, Any]) -> str:
    if name == "get_network_summary":
        data = _summary(db)
        data["devices"] = data["devices"][:60]
        return json.dumps(data, default=str)
    if name == "get_usage":
        period = str(args.get("period", "today")).lower()
        days = {"today": 1, "week": 7, "month": 30}.get(period, 1)
        return json.dumps(services.usage_totals(db, days), default=str)
    if name == "get_alerts":
        limit = min(int(args.get("limit", 10) or 10), 50)
        from .models import Alert

        rows = db.query(Alert).order_by(Alert.ts.desc()).limit(limit).all()
        return json.dumps(
            [
                {
                    "ts": services.iso(a.ts),
                    "severity": a.severity,
                    "category": a.category,
                    "title": a.title,
                    "message": a.message,
                }
                for a in rows
            ],
            default=str,
        )
    if name == "get_device":
        d = find_device(db, args.get("identifier"))
        return json.dumps(device_brief(d) if d else {"error": "device not found"}, default=str)
    return json.dumps({"error": f"unknown tool {name}"})


async def run_tool(db, name: str, args: dict[str, Any], conversation_id: int | None) -> tuple[str, AIAction | None]:
    if name in WRITE_TOOLS:
        d = None
        if name != "create_schedule" or args.get("identifier"):
            d = find_device(db, args.get("identifier"))
            if not d:
                return (
                    json.dumps(
                        {
                            "status": "rejected_by_backend",
                            "message": f"No device matches '{args.get('identifier')}'.",
                        }
                    ),
                    None,
                )
        reason = str(args.get("reason") or "Requested by the user in chat")
        action = propose(db, conversation_id, name, args, reason)
        target = device_brief(d)["name"] if d else ""
        return (
            json.dumps(
                {
                    "status": "proposed",
                    "action_id": action.id,
                    "target": target,
                    "message": "The action is stored as a proposal. The user must approve it in the AI page.",
                }
            ),
            action,
        )
    return await read_tool(db, name, args), None


def _openai_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            },
        }
        for t in TOOLS
    ]


def _anthropic_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "input_schema": t["parameters"],
        }
        for t in TOOLS
    ]


# --------------------------------------------------------------------------
# LLM calls
# --------------------------------------------------------------------------
async def _openai_round(
    client: httpx.AsyncClient,
    base_url: str,
    key: str,
    model: str,
    temperature: float,
    messages: list[dict[str, Any]],
) -> dict[str, Any]:
    resp = await client.post(
        base_url.rstrip("/") + "/chat/completions",
        headers={"Authorization": f"Bearer {key}"} if key else {},
        json={
            "model": model,
            "messages": messages,
            "tools": _openai_tools(),
            "tool_choice": "auto",
            "temperature": temperature,
        },
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"AI provider HTTP {resp.status_code}: {resp.text[:300]}")
    message = resp.json()["choices"][0]["message"]
    calls = []
    for call in message.get("tool_calls") or []:
        try:
            args = json.loads(call["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        calls.append({"id": call.get("id"), "name": call["function"]["name"], "args": args})
    return {"text": message.get("content") or "", "tool_calls": calls, "raw": message}


async def _anthropic_round(
    client: httpx.AsyncClient,
    base_url: str,
    key: str,
    model: str,
    temperature: float,
    system: str,
    messages: list[dict[str, Any]],
) -> dict[str, Any]:
    resp = await client.post(
        base_url.rstrip("/") + "/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
        json={
            "model": model,
            "system": system,
            "messages": messages,
            "tools": _anthropic_tools(),
            "max_tokens": 1024,
            "temperature": temperature,
        },
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"AI provider HTTP {resp.status_code}: {resp.text[:300]}")
    blocks = resp.json().get("content", [])
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    calls = [
        {"id": b.get("id"), "name": b.get("name"), "args": b.get("input") or {}}
        for b in blocks
        if b.get("type") == "tool_use"
    ]
    return {"text": text, "tool_calls": calls, "blocks": blocks}


async def _llm_reply(db, conversation: Conversation, history: list[Message], user_text: str) -> tuple[str, list[dict[str, Any]]]:
    settings = settings_store.get_all()
    provider = settings["ai_provider"]
    key = decrypt(settings.get("ai_api_key_enc", ""))
    model = settings.get("ai_model") or "gpt-4o-mini"
    base_url = settings.get("ai_base_url") or "https://api.openai.com/v1"
    temperature = float(settings.get("ai_temperature", 0.2) or 0.2)
    snapshot = json.dumps(_summary(db), default=str)[:24000]
    system = (
        SYSTEM_PROMPT
        + f"\nManagement mode: {settings.get('management_mode')}.\n"
        + f"Measured snapshot (JSON):\n{snapshot}"
    )
    proposed: list[dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=60) as client:
        if provider == "anthropic":
            convo: list[dict[str, Any]] = [
                {"role": m.role, "content": m.content} for m in history if m.role in ("user", "assistant")
            ]
            for _ in range(5):
                result = await _anthropic_round(client, base_url, key, model, temperature, system, convo)
                if not result["tool_calls"]:
                    return result["text"], proposed
                convo.append({"role": "assistant", "content": result["blocks"]})
                tool_results = []
                for call in result["tool_calls"]:
                    output, action = await run_tool(db, call["name"], call["args"], conversation.id)
                    if action:
                        proposed.append({"id": action.id, "tool": action.tool, "args": call["args"], "rationale": action.rationale})
                    tool_results.append(
                        {"type": "tool_result", "tool_use_id": call["id"], "content": output}
                    )
                convo.append({"role": "user", "content": tool_results})
            return result.get("text") or "I stopped after several tool calls.", proposed

        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        messages += [{"role": m.role, "content": m.content} for m in history if m.role in ("user", "assistant")]
        if not messages or messages[-1].get("content") != user_text:
            messages.append({"role": "user", "content": user_text})
        for _ in range(5):
            result = await _openai_round(client, base_url, key, model, temperature, messages)
            if not result["tool_calls"]:
                return result["text"], proposed
            messages.append(result["raw"])
            for call in result["tool_calls"]:
                output, action = await run_tool(db, call["name"], call["args"], conversation.id)
                if action:
                    proposed.append({"id": action.id, "tool": action.tool, "args": call["args"], "rationale": action.rationale})
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": output})
        return result.get("text") or "I stopped after several tool calls.", proposed


# --------------------------------------------------------------------------
# Rule-based fallback
# --------------------------------------------------------------------------
def _fmt_bytes(value: float | None) -> str:
    if value is None:
        return "not measured"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{size:.0f} B"
        size /= 1024
    return "unknown"


def _proposal_text(action: AIAction) -> str:
    rationale = action.rationale.rstrip(" .")
    return f"Proposal #{action.id}: {action.tool} — {rationale}. Use Approve or Reject in this page."


def fallback_reply(db, text: str) -> tuple[str, list[dict[str, Any]]]:
    lower = text.lower()
    summary = _summary(db)
    devices = summary["devices"]
    proposed: list[dict[str, Any]] = []

    def propose_named(tool: str, args: dict[str, Any], rationale: str) -> None:
        action = propose(db, None, tool, args, rationale)
        proposed.append({"id": action.id, "tool": tool, "args": args, "rationale": rationale})

    def find(identifier: str):
        return find_device(db, identifier)

    # "limit my TV to 5 Mbps"
    limit_match = re.search(
        r"(?:limit|cap|throttle|set)\s+(.+?)\s+(?:to|at)\s+(\d+(?:[.,]\d+)?)\s*(?:mbps|mbit)", lower
    )
    if limit_match:
        name, value = limit_match.group(1).strip(), float(limit_match.group(2).replace(",", "."))
        d = find(name)
        if d:
            upload = "upload" in lower
            args = {
                "identifier": d.mac,
                "download_mbps": None if upload else value,
                "upload_mbps": value if upload else None,
                "reason": f"User asked to limit {d.name} to {value} Mbps",
            }
            propose_named("set_speed_limit", args, f"Limit {d.name} to {value} Mbps on the {'upload' if upload else 'download'} side. {d.name} is enforced only if the router supports QoS.")
            return (
                f"DETECTED: {d.name} ({d.ip or d.mac}) is {'online' if d.online else 'offline'}. "
                + _proposal_text(db.get(AIAction, proposed[-1]["id"])),
                proposed,
            )
        return (f"I could not find a device named '{name}' in the measured device list.", proposed)

    # "block/pause my TV"
    for keyword in ("block", "pause", "disconnect"):
        if lower.startswith(keyword) or f" {keyword} " in f" {lower} ":
            rest = re.sub(r".*?\b(?:block|pause|disconnect)\b", "", lower).strip()
            rest = re.sub(r"^(?:my|the|device)\s+", "", rest).strip()
            if rest:
                d = find(rest)
                if d:
                    tool = "block_device" if keyword == "block" else "pause_device"
                    propose_named(
                        tool,
                        {"identifier": d.mac, "reason": f"User asked to {keyword} {d.name}"},
                        f"{keyword.capitalize()} {d.name} through the router. This needs a router with a supported management API.",
                    )
                    return (_proposal_text(db.get(AIAction, proposed[-1]["id"])), proposed)

    # "unblock X"
    if "unblock" in lower or "resume" in lower:
        d = find(re.sub(r".*?\b(?:unblock|resume)\b", "", lower).strip())
        if d:
            propose_named("unblock_device", {"identifier": d.mac, "reason": f"User asked to unblock {d.name}"}, f"Restore access for {d.name}.")
            return (_proposal_text(db.get(AIAction, proposed[-1]["id"])), proposed)

    # "give my PC higher priority"
    if "priority" in lower or "prioritize" in lower:
        rest = re.sub(r".*?\b(?:priority|prioritize|prioritise)\b", "", lower).strip()
        d = find(re.sub(r"^(?:my|the)\s+", "", rest).strip()) if rest else None
        if d:
            propose_named(
                "set_priority",
                {"identifier": d.mac, "priority": "high", "reason": f"User asked to prioritize {d.name}"},
                f"Give {d.name} high priority. The router must support priority or a QoS queue.",
            )
            return (_proposal_text(db.get(AIAction, proposed[-1]["id"])), proposed)

    # Questions -------------------------------------------------------------
    if "most internet" in lower or "which device is consuming" in lower or "top device" in lower:
        with_counters = [d for d in devices if d.get("rx_bytes") or d.get("tx_bytes")]
        if with_counters:
            top = sorted(with_counters, key=lambda d: (d.get("rx_bytes") or 0) + (d.get("tx_bytes") or 0), reverse=True)[0]
            total = (top.get("rx_bytes") or 0) + (top.get("tx_bytes") or 0)
            return (
                f"DETECTED: {top['name']} used the most data since tracking started: {_fmt_bytes(total)} "
                f"(download {_fmt_bytes(top.get('rx_bytes'))}, upload {_fmt_bytes(top.get('tx_bytes'))}).",
                proposed,
            )
        return (
            "DETECTED: the current router does not report per-device byte counters. "
            f"Right now the host link uses {summary['download_mbps']:.2f} Mbps down and {summary['upload_mbps']:.2f} Mbps up. "
            "ASSUMPTION: I cannot name the top device without router counters. "
            "Connect OpenWrt, MikroTik or UniFi in Settings > Router to get per-device usage.",
            proposed,
        )

    if "slow" in lower or "problem" in lower or "why" in lower:
        facts = [
            f"Latency to the gateway is {summary['latency_ms'] if summary['latency_ms'] is not None else 'not measured'} ms",
            f"packet loss is {summary['packet_loss_percent'] if summary['packet_loss_percent'] is not None else 'not measured'}%",
            f"Wi-Fi signal is {summary['signal_percent'] if summary['signal_percent'] is not None else 'not measured'}%",
            f"link rate is {summary['link_rate_mbps'] if summary['link_rate_mbps'] is not None else 'not measured'} Mbps",
        ]
        advice = []
        if summary.get("latency_ms") and summary["latency_ms"] > 80:
            advice.append("High latency to the router. Check Wi-Fi distance and channel congestion.")
        if summary.get("packet_loss_percent") and summary["packet_loss_percent"] > 1:
            advice.append("Packet loss is visible. Move closer to the router or use Ethernet.")
        if summary.get("signal_percent") is not None and summary["signal_percent"] < 50:
            advice.append("Weak Wi-Fi signal. Change the router position or the 5 GHz channel.")
        if not advice:
            advice.append("The local measurements look healthy. If browsing is slow, test with Run speed test to compare ISP speed.")
        return ("DETECTED: " + "; ".join(facts) + ".\nRecommendations: " + " ".join(advice), proposed)

    if "suspicious" in lower or "unknown" in lower:
        unknown = [d for d in devices if not d.get("trusted")]
        if not unknown:
            return ("DETECTED: every discovered device is marked trusted. I do not see unknown devices.", proposed)
        lines = [
            f"- {d['name']} ({d['mac']}, {d['ip'] or 'no IP'}, {d['type']}) online={d['online']}"
            for d in unknown[:10]
        ]
        return (
            "DETECTED: these devices are not marked trusted. An unfamiliar device is not automatically malicious.\n"
            + "\n".join(lines)
            + "\nNext step: check each device on the Security page and mark the ones you recognize as trusted.",
            proposed,
        )

    if "how much" in lower or "usage" in lower or "used" in lower:
        today = services.usage_totals(db, 1)
        if not today["tracked"]:
            return (
                "DETECTED: no per-device usage counters are available from the current router. "
                "The host agent cannot see traffic of other devices. Connect a supported router to collect usage.",
                proposed,
            )
        return (
            f"DETECTED today: download {_fmt_bytes(today['rx_bytes'])}, upload {_fmt_bytes(today['tx_bytes'])}.",
            proposed,
        )

    if "optimize" in lower or "recommend" in lower or "better" in lower:
        trusted_online = [d for d in devices if d["online"] and d["trusted"]]
        heavy = sorted(
            [d for d in devices if (d.get("rx_bytes") or 0) + (d.get("tx_bytes") or 0) > 0],
            key=lambda d: (d.get("rx_bytes") or 0) + (d.get("tx_bytes") or 0),
            reverse=True,
        )[:3]
        lines = ["DETECTED facts:"]
        lines.append(f"- {len(devices)} devices discovered, {sum(1 for d in devices if d['online'])} online.")
        lines.append(f"- Latency {summary['latency_ms']} ms, packet loss {summary['packet_loss_percent']}%.")
        if heavy:
            lines.append("- Top data users: " + ", ".join(f"{d['name']} ({_fmt_bytes((d.get('rx_bytes') or 0) + (d.get('tx_bytes') or 0))})" for d in heavy) + ".")
        else:
            lines.append("- Per-device usage counters are not available from this router.")
        if trusted_online:
            lines.append("ASSUMPTION: your trusted online devices deserve priority: " + ", ".join(d["name"] for d in trusted_online[:5]) + ".")
        lines.append("Recommendation: set limits on guest or unknown devices, keep your work computer on high priority, and use a schedule to pause entertainment devices at night.")
        return ("\n".join(lines), proposed)

    return (
        "I can answer questions about measured network state, propose device blocks, limits, priorities and schedules. "
        "No AI API key is configured, so I use the built-in rule engine. Add a key in Settings > AI to get free-form answers.",
        proposed,
    )


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def get_or_create_conversation(db, conversation_id: int | None) -> Conversation:
    if conversation_id:
        conv = db.get(Conversation, conversation_id)
        if conv:
            return conv
    conv = Conversation(title="New conversation")
    db.add(conv)
    db.flush()
    return conv


async def chat(db, message: str, conversation_id: int | None = None) -> dict[str, Any]:
    conv = get_or_create_conversation(db, conversation_id)
    if conv.title == "New conversation":
        conv.title = message.strip()[:80] or "New conversation"
    user_msg = Message(conversation_id=conv.id, role="user", content=message)
    db.add(user_msg)
    db.flush()
    history = (
        db.query(Message)
        .filter(Message.conversation_id == conv.id)
        .order_by(Message.id.asc())
        .all()
    )
    provider = settings_store.get("ai_provider", "none")
    key = decrypt(settings_store.get("ai_api_key_enc", ""))
    proposed: list[dict[str, Any]] = []
    engine = "rules"
    error = ""
    if provider in ("openai", "anthropic", "ollama") and (key or provider == "ollama"):
        try:
            reply, proposed = await _llm_reply(db, conv, history, message)
            engine = provider
        except Exception as exc:
            log.exception("AI provider failed")
            error = str(exc)
            reply, proposed = fallback_reply(db, message)
            reply += f"\n\nNote: the AI provider failed ({error[:160]}). This answer comes from the rule engine."
    else:
        reply, proposed = fallback_reply(db, message)
    for item in proposed:
        row = db.get(AIAction, item["id"])
        if row and row.conversation_id is None:
            row.conversation_id = conv.id
    assistant = Message(
        conversation_id=conv.id,
        role="assistant",
        content=reply,
        meta=json.dumps({"engine": engine, "proposed": proposed, "error": error}),
    )
    db.add(assistant)
    db.flush()
    return {
        "conversation_id": conv.id,
        "message": {"id": assistant.id, "role": "assistant", "content": reply, "ts": services.iso(assistant.ts)},
        "engine": engine,
        "proposed_actions": proposed,
        "error": error,
    }


async def execute_action(db, action_id: int) -> dict[str, Any]:
    action = db.get(AIAction, action_id)
    if not action:
        return {"ok": False, "message": "Action not found"}
    if action.status != "proposed":
        return {"ok": False, "message": f"Action is already {action.status}"}
    mode = settings_store.get("management_mode", "manual")
    if mode != "assist":
        action.status = "rejected"
        action.result = "Manual mode: the AI cannot execute actions. Apply the change from Network Control."
        return {"ok": False, "message": action.result, "status": action.status}
    try:
        args = json.loads(action.args or "{}")
    except ValueError:
        args = {}
    if action.tool == "create_schedule":
        device = find_device(db, args.get("identifier"))
        if not device:
            return _finish(db, action, False, "Device not found")
        schedule = Schedule(
            name=str(args.get("name") or f"AI schedule for {device.name}")[:120],
            target_mac=device.mac,
            action=str(args.get("action", "pause")),
            params=json.dumps(args.get("params") or {}),
            start_time=str(args.get("start_time", "23:00")),
            end_time=str(args.get("end_time", "07:00")),
            days=",".join(str(d) for d in (args.get("days") or list(range(7)))),
            created_by="ai",
        )
        db.add(schedule)
        return _finish(db, action, True, f"Schedule '{schedule.name}' created")

    device = find_device(db, args.get("identifier"))
    if not device:
        return _finish(db, action, False, "Device not found")
    mapping = {
        "block_device": ("block", {}),
        "unblock_device": ("unblock", {}),
        "pause_device": ("pause", {}),
        "set_speed_limit": (
            "limits",
            {
                "dl_limit_mbps": args.get("download_mbps"),
                "ul_limit_mbps": args.get("upload_mbps"),
            },
        ),
        "set_priority": ("priority", {"priority": args.get("priority", "normal")}),
    }
    if action.tool not in mapping:
        return _finish(db, action, False, f"Unsupported AI tool {action.tool}")
    control_action, params = mapping[action.tool]
    result = await services.control_device(db, device, control_action, params, actor="ai")
    return _finish(
        db,
        action,
        bool(result.get("ok") and result.get("enforced")),
        result.get("message", ""),
        result.get("enforced", False),
    )


def _finish(db, action: AIAction, ok: bool, message: str, enforced: bool | None = None) -> dict[str, Any]:
    action.status = "executed" if ok else "failed"
    action.result = message
    return {"ok": ok, "message": message, "status": action.status, "enforced": enforced}
