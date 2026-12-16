export interface Snapshot {
  type: 'snapshot'
  ts: string
  connection: 'online' | 'offline'
  download_mbps: number
  upload_mbps: number
  latency_ms: number | null
  packet_loss: number | null
  jitter_ms: number | null
  ssid: string | null
  signal_percent: number | null
  radio_type: string | null
  channel: string | null
  link_rx_mbps: number | null
  link_tx_mbps: number | null
  host_ip: string | null
  gateway: string | null
  devices_total: number
  devices_online: number
  devices_blocked: number
  unacked_alerts: number
  uptime_s: number | null
  router: {
    platform: string
    status: string
    enabled: boolean
    capabilities: Record<string, boolean>
    wan_up: boolean | null
    ssid: string
  }
  wifi: {
    ssid?: string | null
    signal_percent?: number | null
    radio_type?: string | null
    channel?: string | null
    rx_link_mbps?: number | null
    tx_link_mbps?: number | null
  }
  mode: 'manual' | 'assist'
  monitored_by: string
}

export interface Device {
  id: number
  mac: string
  ip: string
  hostname: string
  name: string
  vendor: string
  device_type: string
  is_wireless: boolean | null
  source: string
  trusted: boolean
  blocked: boolean
  paused: boolean
  priority: 'low' | 'normal' | 'high'
  dl_limit_mbps: number | null
  ul_limit_mbps: number | null
  online: boolean
  limit_enforced: boolean
  block_enforced: boolean
  last_control_error: string
  rx_bytes: number | null
  tx_bytes: number | null
  rx_mbps?: number | null
  tx_mbps?: number | null
  first_seen: string
  last_seen: string
  rules?: unknown[]
}

export interface Alert {
  id: number
  ts: string
  severity: 'info' | 'warning' | 'critical'
  category: string
  title: string
  message: string
  device_mac: string
  acknowledged: boolean
}

export interface Rule {
  id: number
  name: string
  kind: 'limit' | 'priority' | 'block'
  target_mac: string
  params: Record<string, unknown>
  enabled: boolean
  created_by: string
  last_applied: string | null
  last_result: string
  created_at: string
}

export interface Schedule {
  id: number
  name: string
  target_mac: string
  action: string
  params: Record<string, unknown>
  start_time: string
  end_time: string
  days: number[]
  enabled: boolean
  last_state: string
  last_run: string | null
  created_by: string
}

export interface AIAction {
  id: number
  ts: string
  tool: string
  args: Record<string, unknown>
  rationale: string
  status: string
  result: string
  source: string
  conversation_id: number | null
}

export interface ChatMessage {
  id?: number
  role: string
  content: string
  ts?: string
  meta?: Record<string, unknown>
}

export interface Conversation {
  id: number
  title: string
  created_at: string
}

export interface Settings {
  management_mode: 'manual' | 'assist'
  alert_new_device: boolean
  alert_bandwidth_threshold_mbps: number
  alert_router_offline: boolean
  notify_paused: boolean
  theme: string
  monitoring_interval: number
  discovery_interval: number
  ai_provider: string
  ai_base_url: string
  ai_model: string
  ai_api_key_set: boolean
  ai_temperature: number
  speed_test_auto: boolean
  allow_ai_auto_apply: boolean
}

export interface RouterInfo {
  platform: string
  host: string
  port: number
  use_tls: boolean
  username: string
  site: string
  ssid: string
  enabled: boolean
  status: string
  last_error: string
  capabilities: Record<string, boolean>
  has_password: boolean
  has_token: boolean
  last_checked: string | null
}

export interface UsageTotal {
  days: number
  rx_bytes: number
  tx_bytes: number
  tracked: boolean
  source: string
}

export interface SpeedTestResult {
  download_mbps: number | null
  upload_mbps: number | null
  latency_ms: number | null
  jitter_ms: number | null
  source: string
  error: string
}
