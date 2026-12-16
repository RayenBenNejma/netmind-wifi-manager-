import {
  Camera,
  CircleHelp,
  Gamepad2,
  HardDrive,
  Laptop,
  Monitor,
  Pause,
  Pencil,
  Play,
  Printer,
  RefreshCw,
  Router as RouterIcon,
  Search,
  ShieldCheck,
  ShieldOff,
  Smartphone,
  Tv,
  Wifi,
  Cable,
  Ban,
  Gauge,
  ShieldQuestion,
  type LucideIcon,
} from 'lucide-react'
import { useMemo, useState } from 'react'
import { api, DEVICE_TYPE_LABEL, fmtBytes, fmtMbps, since } from '../api'
import { Badge, Card, Dot, Empty, Modal, Notice, Spinner, Toggle } from '../components/ui'
import { usePolling } from '../live'
import type { Device } from '../types'

const ICONS: Record<string, LucideIcon> = {
  phone: Smartphone,
  laptop: Laptop,
  desktop: Monitor,
  tv: Tv,
  printer: Printer,
  camera: Camera,
  iot: Wifi,
  router: RouterIcon,
  console: Gamepad2,
  nas: HardDrive,
  unknown: CircleHelp,
}

type Dialog =
  | { type: 'block' | 'unblock' | 'pause' | 'resume'; device: Device }
  | { type: 'limit'; device: Device; dl: string; ul: string }
  | { type: 'rename'; device: Device; name: string }
  | null

export default function Devices() {
  const [devices, setDevices] = useState<Device[]>([])
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<'all' | 'online' | 'unknown' | 'blocked'>('all')
  const [dialog, setDialog] = useState<Dialog>(null)
  const [busy, setBusy] = useState<number | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  const [notice, setNotice] = useState<{ tone: 'info' | 'warn' | 'bad' | 'good'; text: string } | null>(null)

  const load = async () => {
    try {
      setDevices(await api<Device[]>('/devices'))
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not load devices' })
    }
  }

  usePolling(load, 10000)

  const refresh = async () => {
    setRefreshing(true)
    try {
      const res = await api<{ count: number }>('/devices/refresh', { method: 'POST' })
      setNotice({ tone: 'good', text: `Discovery finished: ${res.count} devices on the LAN.` })
      await load()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Discovery failed' })
    } finally {
      setRefreshing(false)
    }
  }

  const runAction = async (device: Device, action: string, params: Record<string, unknown> = {}) => {
    setBusy(device.id)
    setNotice(null)
    try {
      const res = await api<{ result: { ok: boolean; message: string; enforced: boolean } }>(
        `/devices/${device.id}/action`,
        { method: 'POST', body: { action, params } },
      )
      setNotice({ tone: res.result.ok ? 'good' : 'warn', text: res.result.message })
      await load()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Action failed' })
    } finally {
      setBusy(null)
      setDialog(null)
    }
  }

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return devices.filter((d) => {
      if (filter === 'online' && !d.online) return false
      if (filter === 'unknown' && d.trusted) return false
      if (filter === 'blocked' && !d.blocked && !d.paused) return false
      if (!q) return true
      return [d.name, d.ip, d.mac, d.vendor, d.hostname, d.device_type]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(q))
    })
  }, [devices, query, filter])

  const enforceLabel = (d: Device) => {
    if (d.limit_enforced) return <Badge tone="good">enforced</Badge>
    if (d.dl_limit_mbps || d.ul_limit_mbps) return <Badge tone="warn">policy only</Badge>
    return <span className="text-[11px] text-slate-600">no limit</span>
  }

  return (
    <div className="space-y-4">
      {notice && (
        <Notice tone={notice.tone} onClose={() => setNotice(null)}>
          {notice.text}
        </Notice>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1">
          <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search name, IP, MAC or vendor"
            className="input pl-9"
          />
        </div>
        <div className="flex items-center rounded-xl border border-white/10 bg-ink-800/70 p-0.5">
          {(
            [
              ['all', 'All'],
              ['online', 'Online'],
              ['unknown', 'Untrusted'],
              ['blocked', 'Restricted'],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              onClick={() => setFilter(key)}
              className={`rounded-[10px] px-2.5 py-1.5 text-[11px] ${
                filter === key ? 'bg-white/[0.08] text-slate-100' : 'text-slate-500 hover:text-slate-300'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <button className="btn-ghost" onClick={refresh} disabled={refreshing}>
          {refreshing ? <Spinner /> : <RefreshCw size={14} />}
          {refreshing ? 'Scanning…' : 'Refresh devices'}
        </button>
      </div>

      <Card className="overflow-hidden">
        {filtered.length === 0 ? (
          <div className="p-6">
            <Empty
              title={devices.length ? 'No device matches this filter' : 'No devices discovered'}
              message="NetMind AI scans the local /24 with ARP and ICMP. Devices that block ICMP may need a router client list."
              icon={<Wifi size={26} />}
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-sm">
              <thead>
                <tr className="bg-white/[0.02]">
                  <th className="table-head px-4 py-3">Device</th>
                  <th className="table-head px-3 py-3">Address</th>
                  <th className="table-head px-3 py-3">Link</th>
                  <th className="table-head px-3 py-3">Rate</th>
                  <th className="table-head px-3 py-3">Consumed</th>
                  <th className="table-head px-3 py-3">Limit</th>
                  <th className="table-head px-3 py-3">Trusted</th>
                  <th className="table-head px-4 py-3 text-right">Controls</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((device) => {
                  const Icon = ICONS[device.device_type] ?? CircleHelp
                  const restricted = device.blocked || device.paused
                  return (
                    <tr key={device.id} className={`row ${restricted ? 'bg-rose-500/[0.03]' : ''}`}>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-3">
                          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-white/[0.06] bg-ink-800 text-slate-400">
                            <Icon size={16} />
                          </span>
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <p className="truncate text-xs font-medium text-slate-100">{device.name}</p>
                              {device.blocked && <Badge tone="bad">blocked</Badge>}
                              {device.paused && <Badge tone="warn">paused</Badge>}
                              {device.priority === 'high' && <Badge tone="accent">high</Badge>}
                            </div>
                            <p className="truncate text-[10px] text-slate-500">
                              {DEVICE_TYPE_LABEL[device.device_type] ?? device.device_type}
                              {device.vendor ? ` · ${device.vendor}` : ''}
                            </p>
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-3">
                        <p className="font-mono text-[11px] text-slate-300">{device.ip || '—'}</p>
                        <p className="font-mono text-[10px] text-slate-600">{device.mac}</p>
                      </td>
                      <td className="px-3 py-3">
                        <span className="flex items-center gap-1.5 text-[11px] text-slate-400">
                          <Dot tone={device.online ? 'good' : 'idle'} />
                          {device.is_wireless === true ? (
                            <>
                              <Wifi size={12} /> Wi-Fi
                            </>
                          ) : device.is_wireless === false ? (
                            <>
                              <Cable size={12} /> Ethernet
                            </>
                          ) : (
                            'unknown'
                          )}
                        </span>
                        <p className="mt-0.5 text-[10px] text-slate-600">seen {since(device.last_seen)}</p>
                      </td>
                      <td className="px-3 py-3 font-mono text-[11px] text-slate-400">
                        {device.rx_mbps != null || device.tx_mbps != null ? (
                          <>
                            <span className="text-accent">↓{fmtMbps(device.rx_mbps)}</span>
                            <br />
                            <span className="text-slate-300">↑{fmtMbps(device.tx_mbps)}</span>
                          </>
                        ) : (
                          <span className="text-slate-600">not tracked</span>
                        )}
                      </td>
                      <td className="px-3 py-3 font-mono text-[11px] text-slate-400">
                        {device.rx_bytes != null || device.tx_bytes != null
                          ? fmtBytes((device.rx_bytes ?? 0) + (device.tx_bytes ?? 0))
                          : '—'}
                      </td>
                      <td className="px-3 py-3">
                        <p className="font-mono text-[11px] text-slate-300">
                          {device.dl_limit_mbps || device.ul_limit_mbps
                            ? `↓${device.dl_limit_mbps ?? '∞'} / ↑${device.ul_limit_mbps ?? '∞'}`
                            : 'unlimited'}
                        </p>
                        <div className="mt-0.5">{enforceLabel(device)}</div>
                      </td>
                      <td className="px-3 py-3">
                        <Toggle
                          checked={device.trusted}
                          onChange={(v) => runAction(device, 'trust', { trusted: v })}
                          disabled={busy === device.id}
                        />
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          <button
                            className="rounded-lg border border-white/10 p-1.5 text-slate-400 hover:text-slate-100 disabled:opacity-40"
                            title={device.paused ? 'Resume internet' : 'Pause internet'}
                            disabled={busy === device.id}
                            onClick={() =>
                              setDialog({ type: device.paused ? 'resume' : 'pause', device })
                            }
                          >
                            {device.paused ? <Play size={14} /> : <Pause size={14} />}
                          </button>
                          <button
                            className="rounded-lg border border-white/10 p-1.5 text-slate-400 hover:text-rose-300 disabled:opacity-40"
                            title={device.blocked ? 'Unblock device' : 'Block device'}
                            disabled={busy === device.id}
                            onClick={() => setDialog({ type: device.blocked ? 'unblock' : 'block', device })}
                          >
                            {device.blocked ? <ShieldCheck size={14} /> : <Ban size={14} />}
                          </button>
                          <button
                            className="rounded-lg border border-white/10 p-1.5 text-slate-400 hover:text-accent disabled:opacity-40"
                            title="Set speed limit"
                            onClick={() =>
                              setDialog({
                                type: 'limit',
                                device,
                                dl: String(device.dl_limit_mbps ?? ''),
                                ul: String(device.ul_limit_mbps ?? ''),
                              })
                            }
                          >
                            <Gauge size={14} />
                          </button>
                          <button
                            className="rounded-lg border border-white/10 p-1.5 text-slate-400 hover:text-slate-100"
                            title="Rename device"
                            onClick={() => setDialog({ type: 'rename', device, name: device.name })}
                          >
                            <Pencil size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <p className="flex items-start gap-2 text-[11px] text-slate-600">
        <ShieldQuestion size={13} className="mt-0.5 shrink-0" />
        An unfamiliar device is not automatically a threat. Check the MAC/vendor, then mark it trusted if you
        recognize it. Blocking and pause need a router integration. Without one, the action is refused and no
        fake state is stored.
      </p>

      {/* Confirmations */}
      <Modal
        open={dialog?.type === 'block' || dialog?.type === 'unblock' || dialog?.type === 'pause' || dialog?.type === 'resume'}
        title={
          dialog?.type === 'block'
            ? 'Block this device?'
            : dialog?.type === 'unblock'
              ? 'Unblock this device?'
              : dialog?.type === 'pause'
                ? 'Pause internet for this device?'
                : 'Resume internet?'
        }
        onClose={() => setDialog(null)}
        footer={
          <>
            <button className="btn-ghost" onClick={() => setDialog(null)}>
              Cancel
            </button>
            <button
              className={
                dialog?.type === 'block' || dialog?.type === 'pause' ? 'btn-danger' : 'btn-primary'
              }
              disabled={!dialog || busy !== null}
              onClick={() => {
                if (!dialog || !('device' in dialog)) return
                void runAction(dialog.device, dialog.type)
              }}
            >
              {busy !== null ? <Spinner /> : null} Confirm
            </button>
          </>
        }
      >
        {dialog && 'device' in dialog && (
          <div className="space-y-2">
            <p>
              Device: <span className="text-slate-100">{dialog.device.name}</span> ({dialog.device.mac})
            </p>
            <p className="text-xs text-slate-500">
              {dialog.type === 'block'
                ? 'The router will drop all traffic from this MAC. The device stays on Wi-Fi.'
                : dialog.type === 'pause'
                  ? 'Internet access is paused. The device can stay on Wi-Fi for local services.'
                  : 'Access will be restored immediately.'}
            </p>
          </div>
        )}
      </Modal>

      <Modal
        open={dialog?.type === 'limit'}
        title="Speed limit"
        onClose={() => setDialog(null)}
        footer={
          <>
            <button className="btn-ghost" onClick={() => setDialog(null)}>
              Cancel
            </button>
            <button
              className="btn-primary"
              disabled={!dialog || dialog.type !== 'limit' || busy !== null}
              onClick={() => {
                if (!dialog || dialog.type !== 'limit') return
                void runAction(dialog.device, 'limits', {
                  dl_limit_mbps: dialog.dl ? Number(dialog.dl) : null,
                  ul_limit_mbps: dialog.ul ? Number(dialog.ul) : null,
                })
              }}
            >
              {busy !== null ? <Spinner /> : null} Apply limit
            </button>
          </>
        }
      >
        {dialog?.type === 'limit' && (
          <div className="space-y-3">
            <p className="text-xs text-slate-500">
              Empty means unlimited. Values are Mbps. The router must support per-client shaping; otherwise the
              limit is stored as a policy and marked "policy only".
            </p>
            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="label mb-1.5 block">Download (Mbps)</span>
                <input
                  className="input"
                  type="number"
                  min={0}
                  step="0.5"
                  value={dialog.dl}
                  onChange={(e) => setDialog({ ...dialog, dl: e.target.value })}
                  placeholder="unlimited"
                />
              </label>
              <label className="block">
                <span className="label mb-1.5 block">Upload (Mbps)</span>
                <input
                  className="input"
                  type="number"
                  min={0}
                  step="0.5"
                  value={dialog.ul}
                  onChange={(e) => setDialog({ ...dialog, ul: e.target.value })}
                  placeholder="unlimited"
                />
              </label>
            </div>
          </div>
        )}
      </Modal>

      <Modal
        open={dialog?.type === 'rename'}
        title="Rename device"
        onClose={() => setDialog(null)}
        footer={
          <>
            <button className="btn-ghost" onClick={() => setDialog(null)}>
              Cancel
            </button>
            <button
              className="btn-primary"
              disabled={!dialog || dialog.type !== 'rename' || busy !== null}
              onClick={() => {
                if (!dialog || dialog.type !== 'rename') return
                void runAction(dialog.device, 'rename', { name: dialog.name })
              }}
            >
              Save name
            </button>
          </>
        }
      >
        {dialog?.type === 'rename' && (
          <div className="space-y-2">
            <span className="label mb-1.5 block">Display name</span>
            <input
              className="input"
              value={dialog.name}
              onChange={(e) => setDialog({ ...dialog, name: e.target.value })}
              autoFocus
            />
            <p className="text-[11px] text-slate-500">
              Only the label in NetMind AI changes. The router hostname stays the same.
            </p>
          </div>
        )}
      </Modal>
    </div>
  )
}
