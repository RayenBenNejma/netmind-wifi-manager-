import {
  Activity,
  ArrowDownToLine,
  ArrowUpFromLine,
  Gauge,
  Router,
  Signal,
  Timer,
  Users,
  Wifi,
} from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtBytes, fmtDateTime, fmtMbps, fmtTime, fmtUptime, since } from '../api'
import { LatencyChart, TrafficChart, type TrafficPoint } from '../components/charts'
import { Badge, Card, Dot, Empty, Notice, Section, Spinner, Stat } from '../components/ui'
import { useLive, usePolling } from '../live'
import type { Alert, Device, SpeedTestResult } from '../types'

interface HistoryResponse {
  samples: {
    ts: string
    download_mbps: number
    upload_mbps: number
    latency_ms: number | null
  }[]
}

export default function Dashboard() {
  const { snapshot } = useLive()
  const [history, setHistory] = useState<TrafficPoint[]>([])
  const [devices, setDevices] = useState<Device[]>([])
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [speed, setSpeed] = useState<SpeedTestResult | null>(null)
  const [speedBusy, setSpeedBusy] = useState(false)
  const [speedError, setSpeedError] = useState('')
  const [chartTab, setChartTab] = useState<'traffic' | 'latency'>('traffic')

  usePolling(async () => {
    try {
      const data = await api<HistoryResponse>('/network/history?minutes=60&points=200')
      setHistory(data.samples)
    } catch {
      /* keep old chart */
    }
  }, 30000)

  usePolling(async () => {
    try {
      setDevices(await api<Device[]>('/devices'))
    } catch {
      /* ignore */
    }
    try {
      setAlerts(await api<Alert[]>('/alerts?limit=5'))
    } catch {
      /* ignore */
    }
  }, 12000)

  // Append live samples between history refreshes.
  useEffect(() => {
    if (!snapshot) return
    const point: TrafficPoint = {
      ts: snapshot.ts,
      download_mbps: snapshot.download_mbps,
      upload_mbps: snapshot.upload_mbps,
      latency_ms: snapshot.latency_ms,
    }
    setHistory((prev) => {
      if (prev.length && prev[prev.length - 1].ts === point.ts) return prev
      return [...prev, point].slice(-240)
    })
  }, [snapshot])

  const runSpeedTest = async () => {
    setSpeedBusy(true)
    setSpeedError('')
    try {
      const result = await api<SpeedTestResult>('/network/speedtest', { method: 'POST' })
      setSpeed(result)
      if (result.error) setSpeedError(result.error)
    } catch (err) {
      setSpeedError(err instanceof Error ? err.message : 'Speed test failed')
    } finally {
      setSpeedBusy(false)
    }
  }

  const topDevices = useMemo(
    () =>
      [...devices]
        .sort((a, b) => ((b.rx_bytes ?? 0) + (b.tx_bytes ?? 0)) - ((a.rx_bytes ?? 0) + (a.tx_bytes ?? 0)))
        .slice(0, 5),
    [devices],
  )

  const s = snapshot
  const loss = s?.packet_loss

  return (
    <div className="space-y-6">
      {s && !s.router.enabled && (
        <Notice tone="info">
          Local agent mode: NetMind AI reads this computer's real traffic and discovers LAN devices, but your
          router exposes no control API. Connect a supported router in{' '}
          <Link to="/settings" className="underline decoration-dotted">
            Settings → Router
          </Link>{' '}
          to enable blocking and limits.
        </Notice>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
        <Stat
          label="Download"
          value={fmtMbps(s?.download_mbps)}
          unit="Mbps"
          icon={<ArrowDownToLine size={15} />}
          tone="accent"
          hint="live host throughput"
        />
        <Stat
          label="Upload"
          value={fmtMbps(s?.upload_mbps)}
          unit="Mbps"
          icon={<ArrowUpFromLine size={15} />}
          hint="live host throughput"
        />
        <Stat
          label="Latency"
          value={s?.latency_ms !== null && s?.latency_ms !== undefined ? s.latency_ms.toFixed(0) : '—'}
          unit="ms"
          icon={<Timer size={15} />}
          tone={s?.latency_ms != null && s.latency_ms > 80 ? 'warn' : 'good'}
          hint={`jitter ${s?.jitter_ms != null ? `${s.jitter_ms.toFixed(1)} ms` : '—'}`}
        />
        <Stat
          label="Packet loss"
          value={loss !== null && loss !== undefined ? loss.toFixed(1) : '—'}
          unit="%"
          icon={<Activity size={15} />}
          tone={loss != null && loss > 1 ? 'warn' : 'good'}
          hint="ICMP to gateway"
        />
        <Stat
          label="Devices"
          value={`${s?.devices_online ?? 0}/${s?.devices_total ?? 0}`}
          icon={<Users size={15} />}
          hint={`${s?.devices_blocked ?? 0} blocked`}
        />
        <Stat
          label="Network uptime"
          value={fmtUptime(s?.uptime_s)}
          icon={<Gauge size={15} />}
          hint={s?.router.platform === 'local' ? 'gateway reachable' : 'router reported'}
        />
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="overflow-hidden p-4 xl:col-span-2">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">Live traffic</h2>
              <p className="text-[11px] text-slate-500">
                Measured every 2 s · last 60 minutes
              </p>
            </div>
            <div className="flex items-center rounded-lg border border-white/10 bg-ink-800/70 p-0.5">
              <button
                onClick={() => setChartTab('traffic')}
                className={`rounded-md px-2.5 py-1 text-[11px] ${
                  chartTab === 'traffic' ? 'bg-white/[0.08] text-slate-100' : 'text-slate-500'
                }`}
              >
                Throughput
              </button>
              <button
                onClick={() => setChartTab('latency')}
                className={`rounded-md px-2.5 py-1 text-[11px] ${
                  chartTab === 'latency' ? 'bg-white/[0.08] text-slate-100' : 'text-slate-500'
                }`}
              >
                Latency
              </button>
            </div>
          </div>
          {chartTab === 'traffic' ? <TrafficChart data={history} /> : <LatencyChart data={history} height={260} />}
        </Card>

        <Card className="p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">Connection</h2>
            <Badge tone={s?.connection === 'online' ? 'good' : 'bad'}>
              <Dot tone={s?.connection === 'online' ? 'good' : 'bad'} pulse />
              {s?.connection ?? 'unknown'}
            </Badge>
          </div>
          <dl className="space-y-2.5 text-xs">
            <Row icon={<Wifi size={13} />} label="Wi-Fi network" value={s?.ssid ?? 'not connected'} mono />
            <Row
              icon={<Signal size={13} />}
              label="Signal"
              value={
                s?.signal_percent != null
                  ? `${s.signal_percent}% · ${s.radio_type ?? ''} ch ${s.channel ?? '—'}`
                  : 'not available'
              }
            />
            <Row
              label="Link rate"
              value={`${fmtMbps(s?.link_rx_mbps, 1)} / ${fmtMbps(s?.link_tx_mbps, 1)} Mbps`}
              mono
            />
            <Row label="Host address" value={s?.host_ip ?? '—'} mono />
            <Row label="Gateway" value={s?.gateway ?? '—'} mono />
            <Row
              icon={<Router size={13} />}
              label="Router integration"
              value={`${s?.router.platform ?? 'local'} · ${s?.router.status ?? 'unconfigured'}`}
            />
            <Row
              label="Per-device stats"
              value={s?.router.capabilities?.per_device_traffic ? 'router counters' : 'not supported'}
            />
            <Row label="Last update" value={s ? fmtTime(s.ts) : '—'} mono />
          </dl>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {s?.router.capabilities &&
              Object.entries(s.router.capabilities).map(([key, enabled]) => (
                <span
                  key={key}
                  className={`rounded-md border px-1.5 py-0.5 text-[10px] ${
                    enabled
                      ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-300'
                      : 'border-white/[0.06] bg-white/[0.02] text-slate-600'
                  }`}
                >
                  {key.replace(/_/g, ' ')}
                </span>
              ))}
          </div>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">Devices</h2>
            <Link to="/devices" className="text-[11px] text-accent hover:underline">
              View all
            </Link>
          </div>
          {topDevices.length === 0 ? (
            <Empty title="No devices yet" message="Device discovery runs at startup and every 60 s." />
          ) : (
            <ul className="space-y-2">
              {topDevices.map((device) => (
                <li key={device.id} className="flex items-center gap-3">
                  <Dot tone={device.online ? 'good' : 'idle'} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs text-slate-200">{device.name}</p>
                    <p className="truncate font-mono text-[10px] text-slate-500">
                      {device.ip || '—'} · {device.vendor || device.device_type}
                    </p>
                  </div>
                  <span className="font-mono text-[10px] text-slate-500">
                    {device.rx_bytes || device.tx_bytes
                      ? fmtBytes((device.rx_bytes ?? 0) + (device.tx_bytes ?? 0))
                      : 'no counters'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">Recent alerts</h2>
            <Link to="/security" className="text-[11px] text-accent hover:underline">
              Security
            </Link>
          </div>
          {alerts.length === 0 ? (
            <Empty title="No alerts" message="New devices and control failures appear here." />
          ) : (
            <ul className="space-y-2.5">
              {alerts.map((alert) => (
                <li key={alert.id} className="flex gap-2.5">
                  <span
                    className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${
                      alert.severity === 'critical'
                        ? 'bg-rose-400'
                        : alert.severity === 'warning'
                          ? 'bg-amber-400'
                          : 'bg-sky-400'
                    }`}
                  />
                  <div className="min-w-0">
                    <p className="truncate text-xs text-slate-200">{alert.title}</p>
                    <p className="truncate text-[10px] text-slate-500">
                      {fmtDateTime(alert.ts)} · {alert.category}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">Speed test</h2>
            <Badge tone="neutral">real HTTP transfer</Badge>
          </div>
          {speed ? (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2">
                <div className="rounded-xl border border-white/[0.06] bg-ink-800/60 p-3">
                  <p className="label">Download</p>
                  <p className="mt-1 font-mono text-lg text-accent">
                    {fmtMbps(speed.download_mbps)} <span className="text-[10px] text-slate-500">Mbps</span>
                  </p>
                </div>
                <div className="rounded-xl border border-white/[0.06] bg-ink-800/60 p-3">
                  <p className="label">Upload</p>
                  <p className="mt-1 font-mono text-lg text-slate-100">
                    {fmtMbps(speed.upload_mbps)} <span className="text-[10px] text-slate-500">Mbps</span>
                  </p>
                </div>
              </div>
              <p className="text-[11px] text-slate-500">
                Latency {speed.latency_ms ?? '—'} ms · source {speed.source}
              </p>
              {speedError && <Notice tone="warn">{speedError}</Notice>}
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              Measure the real ISP speed with a Cloudflare transfer. Takes about 20 seconds and uses data.
            </p>
          )}
          <button className="btn-ghost mt-3 w-full" onClick={runSpeedTest} disabled={speedBusy}>
            {speedBusy ? <Spinner /> : <Activity size={14} />}
            {speedBusy ? 'Testing…' : 'Run speed test'}
          </button>
        </Card>
      </div>

      <Section title="Traffic source" subtitle="Where each number comes from">
        <Card className="grid grid-cols-1 gap-3 p-4 text-[11px] text-slate-400 sm:grid-cols-3">
          <p>
            <span className="text-slate-200">Host throughput:</span> OS network counters on this computer
            (psutil). It covers all traffic of this machine.
          </p>
          <p>
            <span className="text-slate-200">Latency / loss:</span> ICMP ping to the gateway, 3 probes every 5
            s.
          </p>
          <p>
            <span className="text-slate-200">Per-device usage:</span> only when the router exposes counters
            (UniFi, MikroTik WAN). Otherwise it stays empty, never estimated.
          </p>
        </Card>
      </Section>
    </div>
  )
}

function Row({
  label,
  value,
  icon,
  mono,
}: {
  label: string
  value: string
  icon?: React.ReactNode
  mono?: boolean
}) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="flex items-center gap-1.5 text-slate-500">
        {icon}
        {label}
      </dt>
      <dd className={`truncate text-right text-slate-200 ${mono ? 'font-mono text-[11px]' : ''}`}>{value}</dd>
    </div>
  )
}
