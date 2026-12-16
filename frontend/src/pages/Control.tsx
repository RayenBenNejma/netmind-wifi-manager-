import { Ban, CheckCircle2, Gauge, Pause, Play, Router, ShieldCheck, SlidersHorizontal, XCircle } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtMbps } from '../api'
import { Badge, Card, Empty, Modal, Notice, Section, Spinner, Toggle } from '../components/ui'
import { useLive, usePolling } from '../live'
import type { Device, RouterInfo } from '../types'

const CAP_LABELS: Record<string, string> = {
  device_discovery: 'Connected device discovery',
  per_device_traffic: 'Per-device traffic',
  block: 'Block / unblock device',
  pause: 'Pause / resume internet',
  speed_limits: 'Per-device speed limits',
  priority: 'Traffic priority',
  wan_status: 'WAN status',
  ssid: 'Wi-Fi name (SSID)',
  uptime: 'Router uptime',
}

export default function Control() {
  const { snapshot } = useLive()
  const [router, setRouter] = useState<RouterInfo | null>(null)
  const [devices, setDevices] = useState<Device[]>([])
  const [busy, setBusy] = useState<number | null>(null)
  const [notice, setNotice] = useState<{ tone: 'info' | 'warn' | 'bad' | 'good'; text: string } | null>(null)
  const [limit, setLimit] = useState<{ device: Device; dl: string; ul: string } | null>(null)

  const load = async () => {
    try {
      const [r, d] = await Promise.all([api<RouterInfo>('/router'), api<Device[]>('/devices')])
      setRouter(r)
      setDevices(d)
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not load control data' })
    }
  }

  usePolling(load, 15000)

  const act = async (device: Device, action: string, params: Record<string, unknown> = {}) => {
    setBusy(device.id)
    try {
      const res = await api<{ result: { ok: boolean; message: string } }>(`/devices/${device.id}/action`, {
        method: 'POST',
        body: { action, params },
      })
      setNotice({ tone: res.result.ok ? 'good' : 'warn', text: res.result.message })
      setLimit(null)
      await load()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Action failed' })
    } finally {
      setBusy(null)
    }
  }

  const caps = router?.capabilities ?? {}
  const activePlatform = snapshot?.router.platform ?? router?.platform ?? 'local'

  return (
    <div className="space-y-6">
      {notice && (
        <Notice tone={notice.tone} onClose={() => setNotice(null)}>
          {notice.text}
        </Notice>
      )}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="p-4 xl:col-span-2">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Router size={16} className="text-accent" />
              <h2 className="text-sm font-semibold text-slate-100">Router integration</h2>
              <Badge tone={router?.status === 'connected' ? 'good' : router?.enabled ? 'warn' : 'neutral'}>
                {router?.status ?? 'unknown'}
              </Badge>
            </div>
            <Link to="/settings" className="text-[11px] text-accent hover:underline">
              Configure router
            </Link>
          </div>
          <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
            <div>
              <dt className="label">Platform</dt>
              <dd className="mt-0.5 text-slate-200">{activePlatform}</dd>
            </div>
            <div>
              <dt className="label">Address</dt>
              <dd className="mt-0.5 font-mono text-[11px] text-slate-200">
                {router?.host}:{router?.port}
              </dd>
            </div>
            <div>
              <dt className="label">Mode</dt>
              <dd className="mt-0.5 text-slate-200">{snapshot?.mode === 'assist' ? 'AI Assist' : 'Manual'}</dd>
            </div>
            <div>
              <dt className="label">Per-device stats</dt>
              <dd className="mt-0.5 text-slate-200">{caps.per_device_traffic ? 'live' : 'unavailable'}</dd>
            </div>
          </dl>
          {router?.last_error && <Notice tone="warn">{router.last_error}</Notice>}
          <div className="mt-4 grid grid-cols-1 gap-1.5 sm:grid-cols-3">
            {Object.keys(CAP_LABELS).map((key) => {
              const on = !!caps[key]
              return (
                <div
                  key={key}
                  className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-[11px] ${
                    on
                      ? 'border-emerald-400/15 bg-emerald-400/[0.05] text-emerald-300'
                      : 'border-white/[0.05] bg-white/[0.01] text-slate-600'
                  }`}
                >
                  {on ? <CheckCircle2 size={12} /> : <XCircle size={12} />}
                  {CAP_LABELS[key]}
                </div>
              )
            })}
          </div>
        </Card>

        <Card className="p-4">
          <h2 className="text-sm font-semibold text-slate-100">Management mode</h2>
          <p className="mt-1 text-xs leading-relaxed text-slate-400">
            {snapshot?.mode === 'assist'
              ? 'AI Assist: the assistant analyses your network and proposes actions. Every proposal needs your approval on the AI page.'
              : 'Manual: you control every supported action yourself. The AI can explain and recommend, but it cannot execute actions.'}
          </p>
          <div className="mt-3 flex items-center justify-between rounded-xl border border-white/[0.06] bg-ink-800/60 p-3">
            <span className="flex items-center gap-2 text-xs text-slate-300">
              <SlidersHorizontal size={14} className="text-accent" />
              {snapshot?.mode === 'assist' ? 'AI Assist' : 'Manual'}
            </span>
            <Link to="/assistant" className="text-[11px] text-accent hover:underline">
              Open assistant
            </Link>
          </div>
          <ul className="mt-3 space-y-1.5 text-[11px] text-slate-500">
            <li>• Blocking and limits go through the router adapter.</li>
            <li>• Unsupported features are refused, never simulated.</li>
            <li>• Every change is written to the alert history.</li>
          </ul>
        </Card>
      </div>

      <Section title="Manual device controls" subtitle="Pause, block, shape and prioritize connected devices">
        <Card className="overflow-hidden">
          {devices.length === 0 ? (
            <div className="p-6">
              <Empty title="No devices yet" message="Refresh device discovery first." />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-sm">
                <thead>
                  <tr className="bg-white/[0.02]">
                    <th className="table-head px-4 py-3">Device</th>
                    <th className="table-head px-3 py-3">Status</th>
                    <th className="table-head px-3 py-3">Access</th>
                    <th className="table-head px-3 py-3">Priority</th>
                    <th className="table-head px-3 py-3">Download / upload cap</th>
                    <th className="table-head px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {devices.map((device) => (
                    <tr key={device.id} className="row">
                      <td className="px-4 py-3">
                        <p className="text-xs text-slate-100">{device.name}</p>
                        <p className="font-mono text-[10px] text-slate-600">
                          {device.ip || '—'} · {device.mac}
                        </p>
                        {device.last_control_error && (
                          <p className="mt-0.5 max-w-xs truncate text-[10px] text-amber-400/80">
                            {device.last_control_error}
                          </p>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <span className="text-[11px] text-slate-400">{device.online ? 'online' : 'offline'}</span>
                      </td>
                      <td className="px-3 py-3">
                        <div className="flex items-center gap-2">
                          <Toggle
                            checked={device.blocked}
                            disabled={busy === device.id}
                            onChange={(v) => void act(device, v ? 'block' : 'unblock')}
                            label={device.blocked ? 'blocked' : 'allowed'}
                          />
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <select
                          className="rounded-lg border border-white/10 bg-ink-800 px-2 py-1 text-[11px] text-slate-200"
                          value={device.priority}
                          onChange={(e) => void act(device, 'priority', { priority: e.target.value })}
                        >
                          <option value="low">low</option>
                          <option value="normal">normal</option>
                          <option value="high">high</option>
                        </select>
                      </td>
                      <td className="px-3 py-3 font-mono text-[11px] text-slate-300">
                        {device.dl_limit_mbps ? `${fmtMbps(device.dl_limit_mbps, 1)} Mbps` : '∞'} /{' '}
                        {device.ul_limit_mbps ? `${fmtMbps(device.ul_limit_mbps, 1)} Mbps` : '∞'}
                        <div className="mt-0.5">
                          {device.limit_enforced ? (
                            <Badge tone="good">enforced</Badge>
                          ) : device.dl_limit_mbps || device.ul_limit_mbps ? (
                            <Badge tone="warn">policy only</Badge>
                          ) : null}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          <button
                            className="rounded-lg border border-white/10 p-1.5 text-slate-400 hover:text-slate-100"
                            title={device.paused ? 'Resume' : 'Pause internet'}
                            disabled={busy === device.id}
                            onClick={() => void act(device, device.paused ? 'resume' : 'pause')}
                          >
                            {device.paused ? <Play size={14} /> : <Pause size={14} />}
                          </button>
                          <button
                            className="rounded-lg border border-white/10 p-1.5 text-slate-400 hover:text-rose-300"
                            title={device.blocked ? 'Unblock' : 'Block'}
                            disabled={busy === device.id}
                            onClick={() => void act(device, device.blocked ? 'unblock' : 'block')}
                          >
                            {device.blocked ? <ShieldCheck size={14} /> : <Ban size={14} />}
                          </button>
                          <button
                            className="rounded-lg border border-white/10 p-1.5 text-slate-400 hover:text-accent"
                            title="Speed limit"
                            onClick={() =>
                              setLimit({
                                device,
                                dl: String(device.dl_limit_mbps ?? ''),
                                ul: String(device.ul_limit_mbps ?? ''),
                              })
                            }
                          >
                            <Gauge size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </Section>

      <Modal
        open={!!limit}
        title={`Speed limit · ${limit?.device.name ?? ''}`}
        onClose={() => setLimit(null)}
        footer={
          <>
            <button className="btn-ghost" onClick={() => setLimit(null)}>
              Cancel
            </button>
            <button
              className="btn-primary"
              disabled={!limit || busy !== null}
              onClick={() =>
                limit &&
                void act(limit.device, 'limits', {
                  dl_limit_mbps: limit.dl ? Number(limit.dl) : null,
                  ul_limit_mbps: limit.ul ? Number(limit.ul) : null,
                })
              }
            >
              {busy !== null ? <Spinner /> : null} Apply
            </button>
          </>
        }
      >
        {limit && (
          <div className="grid grid-cols-2 gap-3">
            <label>
              <span className="label mb-1.5 block">Download (Mbps)</span>
              <input
                className="input"
                type="number"
                value={limit.dl}
                onChange={(e) => setLimit({ ...limit, dl: e.target.value })}
                placeholder="unlimited"
              />
            </label>
            <label>
              <span className="label mb-1.5 block">Upload (Mbps)</span>
              <input
                className="input"
                type="number"
                value={limit.ul}
                onChange={(e) => setLimit({ ...limit, ul: e.target.value })}
                placeholder="unlimited"
              />
            </label>
          </div>
        )}
      </Modal>
    </div>
  )
}
