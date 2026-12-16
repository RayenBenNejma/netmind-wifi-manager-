import {
  Brain,
  CheckCircle2,
  Database,
  Download,
  KeyRound,
  Plug,
  RefreshCw,
  Router,
  Save,
  Server,
  Upload,
  User,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, getToken } from '../api'
import { Badge, Card, Notice, Section, Spinner, Toggle } from '../components/ui'
import type { RouterInfo, Settings } from '../types'

interface Platform {
  id: string
  label: string
  default_port: number
  fields: string[]
  notes: string
  capabilities: Record<string, boolean>
}

interface SystemInfo {
  app: string
  version: string
  os: string
  hostname: string
  host_ip: string | null
  subnet: string | null
  gateway: string | null
  auth_required: boolean
  router: RouterInfo
}

export default function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [router, setRouter] = useState<RouterInfo | null>(null)
  const [platforms, setPlatforms] = useState<Platform[]>([])
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [notice, setNotice] = useState<{ tone: 'info' | 'warn' | 'bad' | 'good'; text: string } | null>(null)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState<string>('')
  const [routerForm, setRouterForm] = useState({
    platform: 'local',
    host: '',
    port: 80,
    use_tls: false,
    verify_tls: true,
    username: '',
    password: '',
    api_token: '',
    site: 'default',
    enabled: false,
  })
  const [aiKey, setAiKey] = useState('')
  const [account, setAccount] = useState({ username: '', password: '' })
  const fileRef = useRef<HTMLInputElement>(null)

  const load = async () => {
    try {
      const [s, r, p, i] = await Promise.all([
        api<Settings>('/settings'),
        api<RouterInfo>('/router'),
        api<Platform[]>('/router/platforms'),
        api<SystemInfo>('/system/info'),
      ])
      setSettings(s)
      setRouter(r)
      setPlatforms(p)
      setInfo(i)
      setRouterForm((prev) => ({
        ...prev,
        platform: r.platform,
        host: r.host,
        port: r.port,
        use_tls: r.use_tls,
        username: r.username,
        site: r.site,
        enabled: r.enabled,
        password: '',
        api_token: '',
      }))
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not load settings' })
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const patchSettings = async (patch: Partial<Settings> & { ai_api_key?: string }) => {
    setSaving(true)
    try {
      const updated = await api<Settings>('/settings', { method: 'PUT', body: patch })
      setSettings(updated)
      setAiKey('')
      setNotice({ tone: 'good', text: 'Settings saved.' })
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not save settings' })
    } finally {
      setSaving(false)
    }
  }

  const saveRouter = async (test: boolean) => {
    setSaving(true)
    setTesting(true)
    setTestResult('')
    try {
      const body: Record<string, unknown> = {
        platform: routerForm.platform,
        host: routerForm.host,
        port: Number(routerForm.port),
        use_tls: routerForm.use_tls,
        verify_tls: routerForm.verify_tls,
        username: routerForm.username,
        site: routerForm.site,
        enabled: routerForm.enabled,
        ssid: routerForm.platform === 'local' ? '' : router?.ssid,
      }
      if (routerForm.password) body.password = routerForm.password
      if (routerForm.api_token) body.api_token = routerForm.api_token
      const res = await api<{ test: { ok: boolean; message: string }; router: RouterInfo }>(
        test ? '/router/test' : '/router',
        { method: test ? 'POST' : 'PUT', body },
      )
      setRouter(res.router)
      setTestResult(`${res.test.ok ? 'Success' : 'Failed'}: ${res.test.message}`)
      setNotice({ tone: res.test.ok ? 'good' : 'warn', text: res.test.message })
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Router test failed' })
    } finally {
      setSaving(false)
      setTesting(false)
    }
  }

  const changePassword = async () => {
    try {
      await api('/settings/password', { method: 'POST', body: account })
      setAccount({ username: '', password: '' })
      setNotice({ tone: 'good', text: 'Account saved. Sign in with the new credentials next time.' })
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not save account' })
    }
  }

  const downloadBackup = async () => {
    const token = getToken()
    const res = await fetch('/api/settings/backup', {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `netmind-backup-${new Date().toISOString().slice(0, 10)}.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  const restoreBackup = async (file: File) => {
    try {
      const text = await file.text()
      const payload = JSON.parse(text)
      const res = await api<{ restored: Record<string, number> }>('/settings/restore', {
        method: 'POST',
        body: payload,
      })
      setNotice({
        tone: 'good',
        text: `Restored ${res.restored.devices} devices, ${res.restored.rules} rules, ${res.restored.schedules} schedules.`,
      })
      await load()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Restore failed' })
    }
  }

  const selectedPlatform = platforms.find((p) => p.id === routerForm.platform)

  if (!settings) {
    return (
      <div className="flex items-center gap-2 text-xs text-slate-500">
        <Spinner /> Loading settings…
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {notice && (
        <Notice tone={notice.tone} onClose={() => setNotice(null)}>
          {notice.text}
        </Notice>
      )}

      <Section
        title="Router connection"
        subtitle="NetMind AI controls the network through the router's own management API"
        action={
          <div className="flex gap-2">
            <button className="btn-ghost" disabled={testing} onClick={() => void saveRouter(true)}>
              {testing ? <Spinner /> : <RefreshCw size={14} />} Test connection
            </button>
            <button className="btn-primary" disabled={saving} onClick={() => void saveRouter(false)}>
              <Save size={14} /> Save
            </button>
          </div>
        }
      >
        <Card className="p-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <label>
              <span className="label mb-1.5 block">Platform</span>
              <select
                className="input"
                value={routerForm.platform}
                onChange={(e) => {
                  const platform = platforms.find((p) => p.id === e.target.value)
                  setRouterForm({
                    ...routerForm,
                    platform: e.target.value,
                    port: platform?.default_port || 80,
                    use_tls: e.target.value === 'mikrotik' || e.target.value === 'unifi',
                    enabled: e.target.value !== 'local',
                  })
                }}
              >
                {platforms.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span className="label mb-1.5 block">Router IP or hostname</span>
              <input
                className="input"
                value={routerForm.host}
                onChange={(e) => setRouterForm({ ...routerForm, host: e.target.value })}
                placeholder="192.168.1.1"
              />
            </label>
            <label>
              <span className="label mb-1.5 block">Port</span>
              <input
                className="input"
                type="number"
                value={routerForm.port}
                onChange={(e) => setRouterForm({ ...routerForm, port: Number(e.target.value) })}
              />
            </label>
            <label className="flex items-end pb-1">
              <Toggle
                checked={routerForm.use_tls}
                onChange={(v) => setRouterForm({ ...routerForm, use_tls: v })}
                label="Use HTTPS"
              />
            </label>
            {routerForm.platform !== 'unifi' && (
              <>
                <label>
                  <span className="label mb-1.5 block">Username</span>
                  <input
                    className="input"
                    value={routerForm.username}
                    onChange={(e) => setRouterForm({ ...routerForm, username: e.target.value })}
                    autoComplete="off"
                  />
                </label>
                <label>
                  <span className="label mb-1.5 block">Password</span>
                  <input
                    className="input"
                    type="password"
                    value={routerForm.password}
                    onChange={(e) => setRouterForm({ ...routerForm, password: e.target.value })}
                    placeholder={router?.has_password ? 'saved — leave empty to keep' : ''}
                    autoComplete="new-password"
                  />
                </label>
              </>
            )}
            {routerForm.platform === 'unifi' && (
              <>
                <label>
                  <span className="label mb-1.5 block">API key</span>
                  <input
                    className="input"
                    type="password"
                    value={routerForm.api_token}
                    onChange={(e) => setRouterForm({ ...routerForm, api_token: e.target.value })}
                    placeholder={router?.has_token ? 'saved — leave empty to keep' : ''}
                  />
                </label>
                <label>
                  <span className="label mb-1.5 block">Site</span>
                  <input
                    className="input"
                    value={routerForm.site}
                    onChange={(e) => setRouterForm({ ...routerForm, site: e.target.value })}
                  />
                </label>
              </>
            )}
            <label className="flex items-end pb-1">
              <Toggle
                checked={routerForm.verify_tls}
                onChange={(v) => setRouterForm({ ...routerForm, verify_tls: v })}
                label="Verify TLS certificate"
              />
            </label>
            <label className="flex items-end pb-1">
              <Toggle
                checked={routerForm.enabled}
                onChange={(v) => setRouterForm({ ...routerForm, enabled: v })}
                label="Use router integration"
              />
            </label>
          </div>

          {selectedPlatform && (
            <div className="mt-4 rounded-xl border border-white/[0.06] bg-ink-800/50 p-3">
              <p className="text-[11px] text-slate-400">{selectedPlatform.notes}</p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {Object.entries(selectedPlatform.capabilities).map(([key, on]) => (
                  <span
                    key={key}
                    className={`rounded-md border px-1.5 py-0.5 text-[10px] ${
                      on
                        ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-300'
                        : 'border-white/[0.06] bg-white/[0.02] text-slate-600'
                    }`}
                  >
                    {key.replace(/_/g, ' ')}
                  </span>
                ))}
              </div>
            </div>
          )}

          <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px]">
            <Badge tone={router?.status === 'connected' ? 'good' : router?.enabled ? 'warn' : 'neutral'}>
              {router?.status ?? 'unconfigured'}
            </Badge>
            <span className="font-mono text-slate-500">
              {router?.platform} · {router?.host}:{router?.port}
            </span>
            {router?.last_error && <span className="text-amber-400">{router.last_error}</span>}
          </div>
          {testResult && <p className="mt-2 text-[11px] text-slate-400">{testResult}</p>}
          {info && (
            <p className="mt-2 text-[10px] text-slate-600">
              Detected: {info.os} · {info.hostname} · {info.host_ip ?? 'no LAN IP'} · gateway{' '}
              {info.gateway ?? 'unknown'}
            </p>
          )}
        </Card>
      </Section>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Section title="AI provider" subtitle="Use any OpenAI-compatible API, Anthropic, or a local Ollama server">
          <Card className="space-y-3 p-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label>
                <span className="label mb-1.5 block">Provider</span>
                <select
                  className="input"
                  value={settings.ai_provider}
                  onChange={(e) => setSettings({ ...settings, ai_provider: e.target.value })}
                >
                  <option value="none">None — rule engine only</option>
                  <option value="openai">OpenAI-compatible</option>
                  <option value="anthropic">Anthropic</option>
                  <option value="ollama">Ollama (local)</option>
                </select>
              </label>
              <label>
                <span className="label mb-1.5 block">Model</span>
                <input
                  className="input"
                  value={settings.ai_model}
                  onChange={(e) => setSettings({ ...settings, ai_model: e.target.value })}
                  placeholder="gpt-4o-mini"
                />
              </label>
            </div>
            <label className="block">
              <span className="label mb-1.5 block">Base URL</span>
              <input
                className="input"
                value={settings.ai_base_url}
                onChange={(e) => setSettings({ ...settings, ai_base_url: e.target.value })}
                placeholder="https://api.openai.com/v1"
              />
            </label>
            <label className="block">
              <span className="label mb-1.5 block">API key</span>
              <input
                className="input"
                type="password"
                value={aiKey}
                onChange={(e) => setAiKey(e.target.value)}
                placeholder={settings.ai_api_key_set ? 'saved — enter a new key to replace' : 'paste key'}
              />
            </label>
            <div className="flex items-center justify-between">
              <Badge tone={settings.ai_api_key_set || settings.ai_provider === 'ollama' ? 'good' : 'warn'}>
                {settings.ai_api_key_set || settings.ai_provider === 'ollama' ? 'configured' : 'no key'}
              </Badge>
              <button
                className="btn-primary"
                disabled={saving}
                onClick={() =>
                  patchSettings({
                    ai_provider: settings.ai_provider,
                    ai_model: settings.ai_model,
                    ai_base_url: settings.ai_base_url,
                    ...(aiKey ? { ai_api_key: aiKey } : {}),
                  })
                }
              >
                <Brain size={14} /> Save AI settings
              </button>
            </div>
            <p className="text-[10px] text-slate-600">
              The API key is encrypted on the server and never sent back to the browser. The assistant only
              receives measured network facts.
            </p>
          </Card>
        </Section>

        <Section title="Management mode" subtitle="Control how much the assistant can do">
          <Card className="space-y-3 p-4">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <button
                className={`rounded-xl border p-3 text-left transition ${
                  settings.management_mode === 'manual'
                    ? 'border-accent/40 bg-accent/[0.06]'
                    : 'border-white/10 hover:border-white/20'
                }`}
                onClick={() => patchSettings({ management_mode: 'manual' })}
              >
                <p className="text-xs font-medium text-slate-100">Manual</p>
                <p className="mt-1 text-[11px] text-slate-500">
                  You apply all changes. The AI can explain and recommend only.
                </p>
              </button>
              <button
                className={`rounded-xl border p-3 text-left transition ${
                  settings.management_mode === 'assist'
                    ? 'border-accent/40 bg-accent/[0.06]'
                    : 'border-white/10 hover:border-white/20'
                }`}
                onClick={() => patchSettings({ management_mode: 'assist' })}
              >
                <p className="text-xs font-medium text-slate-100">AI Assist</p>
                <p className="mt-1 text-[11px] text-slate-500">
                  The AI proposes changes. Nothing runs until you approve it.
                </p>
              </button>
            </div>
          </Card>

          <Section title="Notifications" subtitle="Alerts shown in the Security page">
            <Card className="space-y-3 p-4">
              <div className="flex items-center justify-between">
                <span className="text-xs text-slate-300">New device connected</span>
                <Toggle
                  checked={settings.alert_new_device}
                  onChange={(v) => patchSettings({ alert_new_device: v })}
                />
              </div>
              <div className="flex items-center justify-between">
                <span className="text-xs text-slate-300">Router connection lost</span>
                <Toggle
                  checked={settings.alert_router_offline}
                  onChange={(v) => patchSettings({ alert_router_offline: v })}
                />
              </div>
              <div className="flex items-center justify-between gap-3">
                <span className="text-xs text-slate-300">Bandwidth threshold (Mbps)</span>
                <input
                  className="input !w-24"
                  type="number"
                  value={settings.alert_bandwidth_threshold_mbps}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      alert_bandwidth_threshold_mbps: Number(e.target.value),
                    })
                  }
                  onBlur={() =>
                    patchSettings({
                      alert_bandwidth_threshold_mbps: settings.alert_bandwidth_threshold_mbps,
                    })
                  }
                />
              </div>
              <p className="text-[10px] text-slate-600">0 disables the threshold alert.</p>
            </Card>
          </Section>
        </Section>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Section title="Account" subtitle="Local authentication for this dashboard">
          <Card className="space-y-3 p-4">
            <label className="block">
              <span className="label mb-1.5 block">
                <User size={11} className="mr-1 inline" /> Username
              </span>
              <input
                className="input"
                value={account.username}
                onChange={(e) => setAccount({ ...account, username: e.target.value })}
                placeholder={info?.auth_required ? 'current username' : 'create a username'}
              />
            </label>
            <label className="block">
              <span className="label mb-1.5 block">
                <KeyRound size={11} className="mr-1 inline" /> Password
              </span>
              <input
                className="input"
                type="password"
                value={account.password}
                onChange={(e) => setAccount({ ...account, password: e.target.value })}
                placeholder="minimum 6 characters"
              />
            </label>
            <button
              className="btn-ghost w-full"
              disabled={!account.username || account.password.length < 6}
              onClick={changePassword}
            >
              Save account
            </button>
            <p className="text-[10px] text-slate-600">
              Adding an account turns on the login screen. Passwords use PBKDF2-SHA256.
            </p>
          </Card>
        </Section>

        <Section title="Monitoring" subtitle="Sampling intervals">
          <Card className="space-y-3 p-4">
            <div className="flex items-center justify-between">
              <span className="text-xs text-slate-300">Traffic sample (s)</span>
              <span className="font-mono text-[11px] text-slate-400">{settings.monitoring_interval}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-xs text-slate-300">Device discovery (s)</span>
              <span className="font-mono text-[11px] text-slate-400">{settings.discovery_interval}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-xs text-slate-300">Automatic speed test</span>
              <Toggle
                checked={settings.speed_test_auto}
                onChange={(v) => patchSettings({ speed_test_auto: v })}
              />
            </div>
            <p className="text-[10px] text-slate-600">
              Intervals come from environment variables NMAI_SAMPLE_INTERVAL and NMAI_DISCOVERY_INTERVAL. Restart
              the backend after a change.
            </p>
          </Card>
        </Section>

        <Section title="Backup & restore" subtitle="Devices, rules, schedules and settings">
          <Card className="space-y-3 p-4">
            <button className="btn-ghost w-full" onClick={() => void downloadBackup()}>
              <Download size={14} /> Download backup (JSON)
            </button>
            <input
              ref={fileRef}
              type="file"
              accept="application/json"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) void restoreBackup(file)
                e.target.value = ''
              }}
            />
            <button className="btn-ghost w-full" onClick={() => fileRef.current?.click()}>
              <Upload size={14} /> Restore from file
            </button>
            <p className="text-[10px] text-slate-600">
              Backups never include passwords, session tokens or API keys.
            </p>
          </Card>
        </Section>
      </div>

      <Section title="System" subtitle="Environment detected by the local agent">
        <Card className="grid grid-cols-1 gap-3 p-4 text-[11px] sm:grid-cols-2 lg:grid-cols-4">
          <Info icon={<Server size={13} />} label="App" value={`${info?.app} ${info?.version}`} />
          <Info icon={<Server size={13} />} label="OS" value={info?.os ?? '—'} />
          <Info icon={<Router size={13} />} label="Host / subnet" value={`${info?.host_ip} · ${info?.subnet}`} />
          <Info icon={<Plug size={13} />} label="Router" value={`${info?.router.platform} (${info?.router.status})`} />
          <Info icon={<Database size={13} />} label="Database" value="SQLite · data/netmind.db" />
          <Info icon={<CheckCircle2 size={13} />} label="Login" value={info?.auth_required ? 'enabled' : 'disabled'} />
          <Info icon={<Brain size={13} />} label="AI engine" value={settings.ai_provider === 'none' ? 'rule engine' : settings.ai_provider} />
          <Info icon={<RefreshCw size={13} />} label="Mode" value={settings.management_mode} />
        </Card>
      </Section>
    </div>
  )
}

function Info({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="flex items-start gap-2">
      <span className="mt-0.5 text-slate-600">{icon}</span>
      <div className="min-w-0">
        <p className="label">{label}</p>
        <p className="truncate text-slate-300">{value}</p>
      </div>
    </div>
  )
}
