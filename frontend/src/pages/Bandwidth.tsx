import { ArrowDownToLine, ArrowUpFromLine, Gauge, Plus, SlidersHorizontal, Trash2, TrendingUp } from 'lucide-react'
import { useMemo, useState } from 'react'
import { api, fmtBytes, fmtMbps } from '../api'
import { DailyUsageChart } from '../components/charts'
import { Badge, Card, Empty, Modal, Notice, Section, Spinner, Stat } from '../components/ui'
import { usePolling } from '../live'
import type { Device, Rule } from '../types'

interface Overview {
  usage: {
    today: { rx_bytes: number; tx_bytes: number; tracked: boolean; source: string }
    week: { rx_bytes: number; tx_bytes: number; tracked: boolean; source: string }
    month: { rx_bytes: number; tx_bytes: number; tracked: boolean; source: string }
  }
  daily: { day: string; bytes: number }[]
  devices: (Device & { total_bytes: number; rx_bytes: number; tx_bytes: number })[]
  series_available: boolean
}

export default function Bandwidth() {
  const [overview, setOverview] = useState<Overview | null>(null)
  const [rules, setRules] = useState<Rule[]>([])
  const [devices, setDevices] = useState<Device[]>([])
  const [notice, setNotice] = useState<{ tone: 'info' | 'warn' | 'bad' | 'good'; text: string } | null>(null)
  const [limitTarget, setLimitTarget] = useState<{ device: Device; dl: string; ul: string } | null>(null)
  const [ruleOpen, setRuleOpen] = useState(false)
  const [ruleForm, setRuleForm] = useState({
    name: '',
    kind: 'limit' as 'limit' | 'priority' | 'block',
    target_mac: '',
    dl: '10',
    ul: '5',
    priority: 'high',
  })
  const [busy, setBusy] = useState(false)

  const load = async () => {
    try {
      const [ov, rl, dv] = await Promise.all([
        api<Overview>('/bandwidth/overview'),
        api<Rule[]>('/rules'),
        api<Device[]>('/devices'),
      ])
      setOverview(ov)
      setRules(rl)
      setDevices(dv)
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not load bandwidth data' })
    }
  }

  usePolling(load, 15000)

  const top = useMemo(
    () => (overview ? [...overview.devices].sort((a, b) => b.total_bytes - a.total_bytes).slice(0, 8) : []),
    [overview],
  )
  const max = Math.max(1, ...top.map((d) => d.total_bytes))

  const applyLimit = async (device: Device, dl: string, ul: string) => {
    setBusy(true)
    try {
      const res = await api<{ result: { ok: boolean; message: string } }>(`/devices/${device.id}/action`, {
        method: 'POST',
        body: {
          action: 'limits',
          params: {
            dl_limit_mbps: dl ? Number(dl) : null,
            ul_limit_mbps: ul ? Number(ul) : null,
          },
        },
      })
      setNotice({ tone: res.result.ok ? 'good' : 'warn', text: res.result.message })
      setLimitTarget(null)
      await load()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Limit failed' })
    } finally {
      setBusy(false)
    }
  }

  const setPriority = async (device: Device, priority: string) => {
    try {
      const res = await api<{ result: { ok: boolean; message: string } }>(`/devices/${device.id}/action`, {
        method: 'POST',
        body: { action: 'priority', params: { priority } },
      })
      setNotice({ tone: res.result.ok ? 'good' : 'warn', text: res.result.message })
      await load()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Priority failed' })
    }
  }

  const createRule = async () => {
    setBusy(true)
    try {
      const params =
        ruleForm.kind === 'limit'
          ? { dl_limit_mbps: Number(ruleForm.dl) || null, ul_limit_mbps: Number(ruleForm.ul) || null }
          : ruleForm.kind === 'priority'
            ? { priority: ruleForm.priority }
            : {}
      const res = await api<{ enforced: boolean; message: string }>('/rules', {
        method: 'POST',
        body: {
          name: ruleForm.name || `${ruleForm.kind} rule`,
          kind: ruleForm.kind,
          target_mac: ruleForm.target_mac,
          params,
        },
      })
      setNotice({ tone: res.enforced ? 'good' : 'warn', text: res.message })
      setRuleOpen(false)
      await load()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Rule failed' })
    } finally {
      setBusy(false)
    }
  }

  const toggleRule = async (rule: Rule, enabled: boolean) => {
    await api(`/rules/${rule.id}`, { method: 'PATCH', body: { enabled } })
    await load()
  }

  const deleteRule = async (rule: Rule) => {
    await api(`/rules/${rule.id}`, { method: 'DELETE' })
    await load()
  }

  return (
    <div className="space-y-6">
      {notice && (
        <Notice tone={notice.tone} onClose={() => setNotice(null)}>
          {notice.text}
        </Notice>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat
          label="Today"
          value={fmtBytes((overview?.usage.today.rx_bytes ?? 0) + (overview?.usage.today.tx_bytes ?? 0))}
          icon={<ArrowDownToLine size={15} />}
          hint={overview?.usage.today.tracked ? 'router counters' : 'no counters on this router'}
          tone="accent"
        />
        <Stat
          label="This week"
          value={fmtBytes((overview?.usage.week.rx_bytes ?? 0) + (overview?.usage.week.tx_bytes ?? 0))}
          icon={<TrendingUp size={15} />}
          hint={overview?.usage.week.tracked ? 'router counters' : 'no counters on this router'}
        />
        <Stat
          label="This month"
          value={fmtBytes((overview?.usage.month.rx_bytes ?? 0) + (overview?.usage.month.tx_bytes ?? 0))}
          icon={<TrendingUp size={15} />}
          hint={overview?.usage.month.tracked ? 'router counters' : 'no counters on this router'}
        />
        <Stat
          label="Active limits"
          value={rules.filter((r) => r.enabled && r.kind === 'limit').length}
          icon={<Gauge size={15} />}
          hint={`${devices.filter((d) => d.limit_enforced).length} enforced by router`}
        />
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Section title="Top consumers" subtitle="Total bytes seen by the router since tracking started">
          <Card className="p-4">
            {top.length === 0 || max <= 1 ? (
              <Empty
                title="No per-device counters"
                message="This router does not report per-device usage. NetMind AI does not estimate it. Connect UniFi or MikroTik to see usage per device."
              />
            ) : (
              <ul className="space-y-3">
                {top.map((device) => (
                  <li key={device.id}>
                    <div className="mb-1 flex items-center justify-between text-xs">
                      <span className="truncate text-slate-200">{device.name}</span>
                      <span className="font-mono text-[11px] text-slate-400">{fmtBytes(device.total_bytes)}</span>
                    </div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.05]">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-accent-blue to-accent"
                        style={{ width: `${Math.max(2, (device.total_bytes / max) * 100)}%` }}
                      />
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </Section>

        <Section title="Daily consumption" subtitle="Last 30 days from router counters">
          <Card className="p-4">
            <DailyUsageChart data={overview?.daily ?? []} height={235} />
          </Card>
        </Section>
      </div>

      <Section
        title="Limits & priority"
        subtitle="Per-device maximum speed. Values apply only when the router supports shaping."
      >
        <Card className="overflow-hidden">
          {devices.length === 0 ? (
            <div className="p-6">
              <Empty title="No devices" message="Open Connected Devices and refresh discovery." />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-sm">
                <thead>
                  <tr className="bg-white/[0.02]">
                    <th className="table-head px-4 py-3">Device</th>
                    <th className="table-head px-3 py-3">Download cap</th>
                    <th className="table-head px-3 py-3">Upload cap</th>
                    <th className="table-head px-3 py-3">Priority</th>
                    <th className="table-head px-3 py-3">Enforcement</th>
                    <th className="table-head px-4 py-3 text-right">Edit</th>
                  </tr>
                </thead>
                <tbody>
                  {devices.map((device) => (
                    <tr key={device.id} className="row">
                      <td className="px-4 py-2.5">
                        <p className="text-xs text-slate-200">{device.name}</p>
                        <p className="font-mono text-[10px] text-slate-600">{device.mac}</p>
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[11px] text-slate-300">
                        {device.dl_limit_mbps ? `${fmtMbps(device.dl_limit_mbps, 1)} Mbps` : 'unlimited'}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-[11px] text-slate-300">
                        {device.ul_limit_mbps ? `${fmtMbps(device.ul_limit_mbps, 1)} Mbps` : 'unlimited'}
                      </td>
                      <td className="px-3 py-2.5">
                        <select
                          value={device.priority}
                          onChange={(e) => void setPriority(device, e.target.value)}
                          className="rounded-lg border border-white/10 bg-ink-800 px-2 py-1 text-[11px] text-slate-200"
                        >
                          <option value="low">low</option>
                          <option value="normal">normal</option>
                          <option value="high">high</option>
                        </select>
                      </td>
                      <td className="px-3 py-2.5">
                        {device.limit_enforced ? (
                          <Badge tone="good">enforced</Badge>
                        ) : device.dl_limit_mbps || device.ul_limit_mbps ? (
                          <Badge tone="warn">policy only</Badge>
                        ) : (
                          <span className="text-[11px] text-slate-600">—</span>
                        )}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <button
                          className="btn-ghost !px-2 !py-1 text-[11px]"
                          onClick={() =>
                            setLimitTarget({
                              device,
                              dl: String(device.dl_limit_mbps ?? ''),
                              ul: String(device.ul_limit_mbps ?? ''),
                            })
                          }
                        >
                          <SlidersHorizontal size={12} /> Limits
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </Section>

      <Section
        title="Bandwidth allocation rules"
        subtitle="Persistent rules. The automation engine re-applies enabled rules every 10 minutes."
        action={
          <button className="btn-ghost" onClick={() => setRuleOpen(true)}>
            <Plus size={14} /> New rule
          </button>
        }
      >
        <Card className="overflow-hidden">
          {rules.length === 0 ? (
            <div className="p-6">
              <Empty
                title="No rules yet"
                message="Example: limit the smart TV to 8 Mbps and give your PC high priority."
              />
            </div>
          ) : (
            <ul className="divide-y divide-white/[0.05]">
              {rules.map((rule) => {
                const device = devices.find((d) => d.mac === rule.target_mac)
                return (
                  <li key={rule.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <p className="truncate text-xs font-medium text-slate-100">{rule.name}</p>
                        <Badge tone={rule.kind === 'limit' ? 'info' : rule.kind === 'priority' ? 'accent' : 'bad'}>
                          {rule.kind}
                        </Badge>
                      </div>
                      <p className="truncate text-[10px] text-slate-500">
                        {(device?.name ?? rule.target_mac) || 'no target'} ·{' '}
                        {rule.kind === 'limit'
                          ? `↓${(rule.params.dl_limit_mbps as number | null) ?? '∞'} / ↑${(rule.params.ul_limit_mbps as number | null) ?? '∞'} Mbps`
                          : JSON.stringify(rule.params)}
                        {rule.last_result ? ` · ${rule.last_result}` : ''}
                      </p>
                    </div>
                    <button
                      className={`pill ${
                        rule.enabled
                          ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-300'
                          : 'border-white/10 bg-white/[0.03] text-slate-500'
                      }`}
                      onClick={() => void toggleRule(rule, !rule.enabled)}
                    >
                      {rule.enabled ? 'enabled' : 'disabled'}
                    </button>
                    <button
                      className="rounded-lg border border-white/10 p-1.5 text-slate-500 hover:text-rose-300"
                      onClick={() => void deleteRule(rule)}
                      aria-label="Delete rule"
                    >
                      <Trash2 size={14} />
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </Card>
      </Section>

      <Modal
        open={!!limitTarget}
        title={`Limits for ${limitTarget?.device.name ?? ''}`}
        onClose={() => setLimitTarget(null)}
        footer={
          <>
            <button className="btn-ghost" onClick={() => setLimitTarget(null)}>
              Cancel
            </button>
            <button
              className="btn-primary"
              disabled={busy}
              onClick={() => limitTarget && applyLimit(limitTarget.device, limitTarget.dl, limitTarget.ul)}
            >
              {busy ? <Spinner /> : null} Apply
            </button>
          </>
        }
      >
        {limitTarget && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <label>
                <span className="label mb-1.5 block">Download (Mbps)</span>
                <input
                  className="input"
                  type="number"
                  value={limitTarget.dl}
                  onChange={(e) => setLimitTarget({ ...limitTarget, dl: e.target.value })}
                  placeholder="unlimited"
                />
              </label>
              <label>
                <span className="label mb-1.5 block">Upload (Mbps)</span>
                <input
                  className="input"
                  type="number"
                  value={limitTarget.ul}
                  onChange={(e) => setLimitTarget({ ...limitTarget, ul: e.target.value })}
                  placeholder="unlimited"
                />
              </label>
            </div>
            <p className="text-[11px] text-slate-500">
              If the router refuses or cannot shape this client, the limit stays stored and is shown as
              "policy only".
            </p>
          </div>
        )}
      </Modal>

      <Modal
        open={ruleOpen}
        title="New allocation rule"
        onClose={() => setRuleOpen(false)}
        footer={
          <>
            <button className="btn-ghost" onClick={() => setRuleOpen(false)}>
              Cancel
            </button>
            <button className="btn-primary" disabled={busy} onClick={createRule}>
              {busy ? <Spinner /> : null} Create rule
            </button>
          </>
        }
      >
        <div className="space-y-3">
          <label className="block">
            <span className="label mb-1.5 block">Rule name</span>
            <input
              className="input"
              value={ruleForm.name}
              onChange={(e) => setRuleForm({ ...ruleForm, name: e.target.value })}
              placeholder="TV limit"
            />
          </label>
          <label className="block">
            <span className="label mb-1.5 block">Device</span>
            <select
              className="input"
              value={ruleForm.target_mac}
              onChange={(e) => setRuleForm({ ...ruleForm, target_mac: e.target.value })}
            >
              <option value="">Select a device</option>
              {devices.map((d) => (
                <option key={d.id} value={d.mac}>
                  {d.name} ({d.ip || d.mac})
                </option>
              ))}
            </select>
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label>
              <span className="label mb-1.5 block">Kind</span>
              <select
                className="input"
                value={ruleForm.kind}
                onChange={(e) =>
                  setRuleForm({ ...ruleForm, kind: e.target.value as 'limit' | 'priority' | 'block' })
                }
              >
                <option value="limit">Speed limit</option>
                <option value="priority">Priority</option>
                <option value="block">Block</option>
              </select>
            </label>
            {ruleForm.kind === 'limit' ? (
              <label>
                <span className="label mb-1.5 block">Download (Mbps)</span>
                <input
                  className="input"
                  type="number"
                  value={ruleForm.dl}
                  onChange={(e) => setRuleForm({ ...ruleForm, dl: e.target.value })}
                />
              </label>
            ) : ruleForm.kind === 'priority' ? (
              <label>
                <span className="label mb-1.5 block">Priority</span>
                <select
                  className="input"
                  value={ruleForm.priority}
                  onChange={(e) => setRuleForm({ ...ruleForm, priority: e.target.value })}
                >
                  <option value="high">high</option>
                  <option value="normal">normal</option>
                  <option value="low">low</option>
                </select>
              </label>
            ) : null}
          </div>
          {ruleForm.kind === 'limit' && (
            <label className="block">
              <span className="label mb-1.5 block">Upload (Mbps)</span>
              <input
                className="input"
                type="number"
                value={ruleForm.ul}
                onChange={(e) => setRuleForm({ ...ruleForm, ul: e.target.value })}
              />
            </label>
          )}
        </div>
      </Modal>
    </div>
  )
}
