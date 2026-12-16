import { BellOff, Check, ShieldAlert, ShieldCheck, Trash2, UserX } from 'lucide-react'
import { useMemo, useState } from 'react'
import { api, DEVICE_TYPE_LABEL, fmtDateTime } from '../api'
import { Badge, Card, Dot, Empty, Notice, Section, Toggle } from '../components/ui'
import { usePolling } from '../live'
import type { Alert, Device } from '../types'

const SEVERITY_TONE = {
  info: 'info',
  warning: 'warn',
  critical: 'bad',
} as const

export default function Security() {
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [devices, setDevices] = useState<Device[]>([])
  const [filter, setFilter] = useState<'all' | 'info' | 'warning' | 'critical'>('all')
  const [notice, setNotice] = useState<{ tone: 'info' | 'warn' | 'bad' | 'good'; text: string } | null>(null)

  const load = async () => {
    try {
      const [a, d] = await Promise.all([api<Alert[]>('/alerts?limit=200'), api<Device[]>('/devices')])
      setAlerts(a)
      setDevices(d)
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not load security data' })
    }
  }

  usePolling(load, 10000)

  const untrusted = useMemo(() => devices.filter((d) => !d.trusted), [devices])
  const filtered = filter === 'all' ? alerts : alerts.filter((a) => a.severity === filter)
  const unacked = alerts.filter((a) => !a.acknowledged).length

  const ack = async (alert: Alert) => {
    await api(`/alerts/${alert.id}/ack`, { method: 'POST' })
    await load()
  }

  const ackAll = async () => {
    await api('/alerts/ack-all', { method: 'POST' })
    await load()
  }

  const remove = async (alert: Alert) => {
    await api(`/alerts/${alert.id}`, { method: 'DELETE' })
    await load()
  }

  const trust = async (device: Device, trusted: boolean) => {
    try {
      await api(`/devices/${device.id}/action`, {
        method: 'POST',
        body: { action: 'trust', params: { trusted } },
      })
      await load()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Trust update failed' })
    }
  }

  return (
    <div className="space-y-6">
      {notice && (
        <Notice tone={notice.tone} onClose={() => setNotice(null)}>
          {notice.text}
        </Notice>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Card className="p-4">
          <p className="label">Unacknowledged</p>
          <p className="mt-1 font-mono text-2xl text-amber-300">{unacked}</p>
        </Card>
        <Card className="p-4">
          <p className="label">Critical events</p>
          <p className="mt-1 font-mono text-2xl text-rose-300">
            {alerts.filter((a) => a.severity === 'critical').length}
          </p>
        </Card>
        <Card className="p-4">
          <p className="label">Untrusted devices</p>
          <p className="mt-1 font-mono text-2xl text-sky-300">{untrusted.length}</p>
        </Card>
        <Card className="p-4">
          <p className="label">Events logged</p>
          <p className="mt-1 font-mono text-2xl text-slate-100">{alerts.length}</p>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Section
          title="Alert feed"
          subtitle="Network, device, control and router events"
          action={
            <div className="flex items-center gap-1.5">
              <div className="flex items-center rounded-lg border border-white/10 bg-ink-800/70 p-0.5">
                {(['all', 'info', 'warning', 'critical'] as const).map((key) => (
                  <button
                    key={key}
                    onClick={() => setFilter(key)}
                    className={`rounded-md px-2 py-1 text-[10px] capitalize ${
                      filter === key ? 'bg-white/[0.08] text-slate-100' : 'text-slate-500'
                    }`}
                  >
                    {key}
                  </button>
                ))}
              </div>
              <button className="btn-ghost !px-2 !py-1.5 text-[11px]" onClick={ackAll} title="Acknowledge all">
                <BellOff size={13} /> Ack all
              </button>
            </div>
          }
        >
          <Card className="overflow-hidden">
            {filtered.length === 0 ? (
              <div className="p-6">
                <Empty title="No alerts" message="NetMind AI logs new devices, router errors and control failures here." />
              </div>
            ) : (
              <ul className="max-h-[620px] divide-y divide-white/[0.04] overflow-y-auto">
                {filtered.map((alert) => (
                  <li key={alert.id} className={`flex gap-3 px-4 py-3 ${alert.acknowledged ? 'opacity-55' : ''}`}>
                    <span
                      className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${
                        alert.severity === 'critical'
                          ? 'bg-rose-400'
                          : alert.severity === 'warning'
                            ? 'bg-amber-400'
                            : 'bg-sky-400'
                      }`}
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <p className="text-xs font-medium text-slate-100">{alert.title}</p>
                        <Badge tone={SEVERITY_TONE[alert.severity]}>{alert.severity}</Badge>
                        <span className="text-[10px] text-slate-600">{alert.category}</span>
                      </div>
                      {alert.message && <p className="mt-0.5 text-[11px] text-slate-400">{alert.message}</p>}
                      <p className="mt-0.5 font-mono text-[10px] text-slate-600">{fmtDateTime(alert.ts)}</p>
                    </div>
                    <div className="flex shrink-0 items-start gap-1">
                      {!alert.acknowledged && (
                        <button
                          className="rounded-lg border border-white/10 p-1.5 text-slate-500 hover:text-emerald-300"
                          onClick={() => void ack(alert)}
                          title="Acknowledge"
                        >
                          <Check size={13} />
                        </button>
                      )}
                      <button
                        className="rounded-lg border border-white/10 p-1.5 text-slate-600 hover:text-rose-300"
                        onClick={() => void remove(alert)}
                        title="Delete"
                      >
                        <Trash2 size={13} />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </Section>

        <Section title="Device trust" subtitle="Mark devices you recognize as trusted">
          <Card className="overflow-hidden">
            {untrusted.length === 0 ? (
              <div className="p-6">
                <Empty title="All devices trusted" icon={<ShieldCheck size={24} />} />
              </div>
            ) : (
              <ul className="divide-y divide-white/[0.04]">
                {untrusted.map((device) => (
                  <li key={device.id} className="flex items-center gap-3 px-4 py-3">
                    <Dot tone={device.online ? 'good' : 'idle'} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs text-slate-100">{device.name}</p>
                      <p className="truncate font-mono text-[10px] text-slate-500">
                        {device.mac} · {device.ip || 'no IP'}
                      </p>
                      <p className="truncate text-[10px] text-slate-600">
                        {DEVICE_TYPE_LABEL[device.device_type] ?? device.device_type} ·{' '}
                        {device.vendor || 'vendor unknown'}
                      </p>
                    </div>
                    <Toggle checked={false} onChange={(v) => void trust(device, v)} label="trust" />
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <p className="mt-2 flex gap-1.5 text-[11px] text-slate-500">
            <UserX size={13} className="mt-0.5 shrink-0" />
            An unknown MAC is not proof of malicious activity. Check the device label or router admin page before
            you block it.
          </p>
        </Section>

        <Section title="Security notes" subtitle="What this build does and does not do">
          <Card className="space-y-3 p-4 text-[11px] leading-relaxed text-slate-400">
            <p className="flex gap-2">
              <ShieldAlert size={14} className="mt-0.5 shrink-0 text-amber-300" />
              NetMind AI does not inspect packet contents. It shows connection facts and control events.
            </p>
            <p className="flex gap-2">
              <ShieldCheck size={14} className="mt-0.5 shrink-0 text-emerald-300" />
              Router and AI credentials are encrypted at rest with a local key. They never reach the browser.
            </p>
            <p className="flex gap-2">
              <ShieldCheck size={14} className="mt-0.5 shrink-0 text-emerald-300" />
              AI cannot change passwords, DNS or firewall settings. It cannot disconnect you or the router.
            </p>
            <p className="flex gap-2">
              <ShieldCheck size={14} className="mt-0.5 shrink-0 text-emerald-300" />
              Every AI write action needs approval in AI Assist mode and is kept in the action history.
            </p>
          </Card>
        </Section>
      </div>
    </div>
  )
}
