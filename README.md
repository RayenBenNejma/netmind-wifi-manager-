# NetMind AI — Smart Home Wi‑Fi Manager

NetMind AI is a self‑hosted dashboard that monitors your home network, manages
devices through a supported router API, and includes an AI assistant that works
only from measured facts.

It is a real application: the backend collects live data from the operating
system, discovers LAN devices, stores history in SQLite, and sends commands to
the router through its own management API. When a feature is not supported by
your router, the app says so and does not fake the result.

---

## 1. What was found on this machine

The first start inspects the environment automatically. The build in this
repository was developed and tested on:

| Item | Value |
| --- | --- |
| Host OS | Windows 11 |
| Wi‑Fi adapter | Realtek 8852BE (Wi‑Fi 6) |
| Host LAN address | 192.168.1.14/24 |
| Gateway | 192.168.1.1 |
| Router | TOPNET VN020‑FN6 (Realtek SDK web UI, `RTK Web 0.9`) |
| Router API | **None public** — only an MD5 login form at `/login.htm` |
| Devices found | Gateway + 2 LAN clients (ARP + ICMP sweep) |

Because the router exposes no management API, the running configuration uses
the **local agent**. It measures real data and discovers devices, but it cannot
block or limit other devices. This is shown in the UI, not hidden.

To enable control, connect a router from the supported list in
**Settings → Router**, or install the optional OpenWrt QoS helper
(`agent/openwrt/netmind-qos.sh`).

---

## 2. Features

**Dashboard**
- Live download/upload from OS counters, latency and packet loss from ICMP.
- SSID, signal, radio type, channel, Wi‑Fi link rate, host IP, gateway.
- Uptime, device counts, router status and capability list.
- 60‑minute traffic and latency charts (Recharts), real speed test via
  Cloudflare HTTP transfers.

**Connected devices**
- ARP + ICMP discovery of the local /24, reverse DNS, OUI vendor lookup.
- Device type guess (phone, laptop, TV, IoT…), Wi‑Fi/Ethernet when the router
  reports it, traffic rates and totals when router counters exist.
- Pause/resume, block/unblock, download/upload caps, priority, rename, trust.
- Confirmation dialog before block/pause. Failures are reported and stored.

**Bandwidth**
- Daily/weekly/monthly usage from router counters only (no estimates).
- Top consumers, per‑device limits, priorities, persistent allocation rules.
- Charts for daily consumption and per‑device series when available.

**AI assistant (NetMind AI Assistant)**
- Chat with tool calling (OpenAI‑compatible, Anthropic, Ollama).
- Read tools use measured facts. Write tools become **proposals**.
- Manual mode: AI cannot execute anything.
- AI Assist mode: you approve each proposal; the backend applies it.
- Rule‑based fallback answers the main questions with no API key.
- Full action history and conversation storage.

**Automation**
- Weekly schedules (cross‑midnight supported, local time of the host).
- Actions: pause, resume, block, unblock, speed limit, priority.
- Schedules reverse themselves when the window ends.
- Persistent rules re‑applied every 10 minutes.

**Security & alerts**
- New devices, unknown devices, router errors, failed control operations,
  configuration changes, bandwidth thresholds.
- Trust toggles; the app never labels an unfamiliar device as malicious.

**Settings**
- Router connection, AI provider, theme, notifications, account password,
  backup/restore, environment information.

---

## 3. Architecture

```
frontend/            React 18 + TypeScript + Vite + Tailwind + Recharts + Lucide
  src/pages/         Dashboard, Devices, Bandwidth, Control, Assistant,
                     Automation, Security, Settings
backend/app/
  main.py            FastAPI app, lifespan, WebSocket, static SPA serving
  api.py             REST endpoints
  services.py        runtime state, collectors, device sync, controls, alerts
  collector.py       OS throughput, Wi‑Fi link, ping, speed test
  discovery.py       ARP/ICMP discovery, OUI vendor, type heuristics
  routers/           adapter layer: local, openwrt, mikrotik, unifi
  ai.py              tools, LLM calls, proposal/approval flow, rule fallback
  automation.py      schedules and persistent rules
  models.py          SQLAlchemy tables
  security.py        encrypted credentials, PBKDF2 passwords, sessions
  settings_store.py  settings with safe defaults
agent/openwrt/       optional OpenWrt tc/HTB QoS helper
```

- REST + WebSocket: `/api/ws/live` pushes a snapshot every 2 seconds.
- SQLite by default at `backend/data/netmind.db` (WAL mode).
  PostgreSQL is supported with `NMAI_DATABASE_URL=postgresql+psycopg://...`
  after installing `psycopg[binary]`.
- Background loops: throughput (2 s), latency (5 s), Wi‑Fi (20 s), router
  status (60 s), discovery (60 s), thresholds (15 s), automation (15 s),
  retention cleanup (1 h).

---

## 4. Installation

Requirements: Python 3.11+, Node.js 18+.

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend\requirements.txt
cd frontend
npm install
npm run build
cd ..
```

Run:

```powershell
.\start.ps1
```

Or manually:

```powershell
cd backend
..\.venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8760
```

### Linux / macOS

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
(cd frontend && npm install && npm run build)
./start.sh
```

Open **http://localhost:8760** (the app is served by FastAPI; no separate web
server is needed). Port 8760 is used because 8000 is often taken on Windows.

### Development mode

```bash
# terminal 1
cd backend
..\.venv\Scripts\python -m uvicorn app.main:app --reload --port 8760

# terminal 2
cd frontend
npm run dev
```

Vite proxies `/api` to `http://127.0.0.1:8760`.

### Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `NMAI_DATABASE_URL` | SQLite in `backend/data` | SQLAlchemy URL |
| `NMAI_DATA_DIR` | `backend/data` | data + encryption key |
| `NMAI_SAMPLE_INTERVAL` | `2` | traffic sample seconds |
| `NMAI_DISCOVERY_INTERVAL` | `60` | device scan seconds |
| `NMAI_AUTOMATION_INTERVAL` | `15` | automation engine seconds |
| `NMAI_SAMPLE_RETENTION_DAYS` | `7` | raw sample retention |

---

## 5. Router compatibility

| Platform | Discovery | Block | Speed limits | Priority | Per‑device traffic |
| --- | --- | --- | --- | --- | --- |
| OpenWrt 21+ (ubus) | ✅ DHCP/hostapd | ✅ uci firewall | ✅ with helper script | ✅ with helper | ❌ |
| MikroTik RouterOS 7 (REST) | ✅ DHCP leases | ✅ filter rule | ✅ simple queue | ✅ queue priority | ⚠️ WAN only |
| UniFi Network (API key) | ✅ controller clients | ✅ stamgr | ✅ bandwidth profile | ❌ | ✅ |
| Local agent (no API) | ✅ ARP/ICMP | ❌ | ❌ | ❌ | ❌ |
| TOPNET VN020‑FN6 | ✅ ARP/ICMP only | ❌ | ❌ | ❌ | ❌ |

**OpenWrt setup**
1. Enable ubus HTTP access; create a user that can call `session`, `system`,
   `uci`, `network.wireless`, `file`.
2. Enter host/user/password in Settings → Router.
3. Optional shaping: copy `agent/openwrt/netmind-qos.sh` to
   `/usr/libexec/netmind/qos.sh`, `chmod +x` it, and install
   `tc ip-full kmod-ifb`. NetMind AI then calls it through `ubus file exec`.

**MikroTik setup**
1. `/ip service enable www-ssl` (or `www` for plain HTTP).
2. Create a user with `read` and `write` policy.
3. Use port 443 (or 80), disable TLS verification only for self‑signed certs.

**UniFi setup**
1. Create a local admin and API key in the UniFi OS console.
2. Enter the controller address (port 443), the API key and the site name.

The adapter reports exact errors (auth failure, unsupported endpoint, timeout)
and never claims success when the router refused.

---

## 6. AI configuration

Settings → AI:

| Provider | Base URL example | Notes |
| --- | --- | --- |
| OpenAI‑compatible | `https://api.openai.com/v1` | any compatible gateway works |
| Anthropic | `https://api.anthropic.com` | tool use conversion included |
| Ollama | `http://localhost:11434/v1` | no key needed |

Without a key, the rule engine answers the supported questions (top consumer,
slow Wi‑Fi, suspicious devices, usage, optimization) using the same measured
snapshot. Every write tool creates a pending proposal; approval runs through
`services.control_device`, the same path as manual controls.

AI safety rules implemented in the backend and system prompt:
- no invented statistics, unknown values stay unknown;
- "DETECTED" vs "ASSUMPTION" wording;
- recommendations include a reason;
- no password, DNS, firewall or Wi‑Fi configuration changes;
- no self‑disconnect of the host or router;
- proposals need approval and are stored in `ai_actions`.

---

## 7. Security

- Router passwords and API keys are encrypted with Fernet; the key lives in
  `backend/data/secret.key` (mode 0600 where supported). Keys never reach the
  browser.
- Dashboard login uses PBKDF2‑SHA256 (310k iterations) and random session
  tokens with 7‑day expiry. Adding an account in Settings enables the login
  screen immediately.
- The API is protected once an account exists. The WebSocket needs a token.
- Backups exclude password hashes, session tokens, credentials and AI keys.
- The app only manages the local network it runs on. Use it only on networks
  you own or are authorized to administer.
- The backend binds to all interfaces so you can open it from a phone; keep
  authentication enabled if you do that.

---

## 8. Using the app

1. **Dashboard** — confirm the connection and live rates. Run a speed test to
   compare the ISP link with current usage.
2. **Connected Devices** — press *Refresh devices* to sweep the LAN. Rename,
   trust, pause, block, limit.
3. **Bandwidth** — set caps and priorities; create persistent rules.
4. **Network Control** — check which router features are really available.
5. **AI Assistant** — switch the header toggle to *AI Assist*, send a command
   such as "Limit my TV to 5 Mbps", then approve the proposal.
6. **Automation** — create a weekly schedule, for example pause a tablet at
   21:00 and resume at 07:00.
7. **Security** — acknowledge alerts and mark known devices as trusted.
8. **Settings** — connect a router, add an AI key, set a password, export a
   backup.

### Backup and restore

`Settings → Backup & restore` downloads a JSON file with devices, rules,
schedules and a redacted copy of settings. Restore accepts that file and merges
devices, rules and schedules.

---

## 9. Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| "Local agent mode" notice | Your router has no API. This is expected for TOPNET/Realtek. |
| Device list is short | Some devices ignore ICMP; check the router admin page or use a supported router. |
| Limits show "policy only" | The router cannot shape that client. Install the OpenWrt helper or add a controller. |
| Speed test fails | No internet access, or Cloudflare blocked. The error is shown, not hidden. |
| Latency looks high on the first sample | The Wi‑Fi radio may be in power saving mode; later samples normally settle. |
| Login prompt after adding an account | Expected. Sign in with the account you just created. |
| Port 8000 already in use | NetMind AI uses 8760 by default for this reason. |

---

## 10. API overview

```
GET  /api/network/snapshot          live facts
GET  /api/network/history           stored traffic samples
POST /api/network/speedtest         real speed test
GET  /api/devices                   devices + live rates
POST /api/devices/refresh           ARP/ICMP sweep
POST /api/devices/{id}/action       block|unblock|pause|resume|limits|priority|rename|trust
GET  /api/bandwidth/overview        usage + limits + series
GET  /api/router                    integration status
PUT  /api/router                    save config + test
POST /api/router/test               test only
GET  /api/schedules, /api/rules     automation
GET  /api/alerts                    events
POST /api/ai/chat                   assistant turn
POST /api/ai/actions/{id}/approve   execute a proposal (AI Assist only)
GET  /api/settings, /api/settings/backup
WS   /api/ws/live                   live snapshot stream
```

Interactive docs: `http://localhost:8760/docs`.

---

## 11. Build status

- Backend imports and runs on Python 3.14 / Windows 11.
- Frontend type‑checks and builds (`npm run build`).
- Verified against the live network: discovery found the gateway and two LAN
  clients; latency, packet loss, SSID and link rate are real values; the AI rule
  engine answered with measured facts; proposals were created; manual mode
  refused execution; AI Assist approval failed honestly because the local agent
  cannot block.
- The OpenWrt, MikroTik and UniFi adapters are implemented against their
  documented APIs but were **not** tested on hardware in this environment. They
  report connection errors instead of simulating success.
