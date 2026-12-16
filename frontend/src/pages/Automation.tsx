import { CalendarClock, Check, Clock, Play, Plus, Trash2, Zap } from 'lucide-react'
import { useState } from 'react'
import { api, fmtDateTime } from '../api'
import { Badge, Card, Empty, Modal, Notice, Section, Spinner, Toggle } from '../components/ui'
import { usePolling } from '../live'
import type { Device, Rule, Schedule } from '../types'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

const ACTIONS = [
  { value: 'pause', label: 'Pause internet' },
  { value: 'resume', label: 'Resume internet' },
  { value: 'block', label: 'Block device' },
  { value: 'unblock', label: 'Unblock device' },
  { value: 'limit', label: 'Apply speed limit' },
  { value: 'priority', label: 'Set priority' },
]

export default function Automation() {
  const [schedules, setSchedules] = useState<Schedule[]>([])
  const [rules, setRules] = useState<Rule[]>([])
  const [devices, setDevices] = useState<Device[]>([])
  const [notice, setNotice] = useState<{ tone: 'info' | 'warn' | 'bad' | 'good'; text: string } | null>(null)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState({
    name: '',
    target_mac: '',
    action: 'pause',
    start_time: '23:00',
    end_time: '07:00',
    days: [0, 1, 2, 3, 4, 5, 6] as number[],
    dl: '5',
    ul: '2',
    priority: 'high',
  })

  const load = async () => {
    try {
      const [sc, rl, dv] = await Promise.all([
        api<Schedule[]>('/schedules'),
        api<Rule[]>('/rules'),
        api<Device[]>('/devices'),
      ])
      setSchedules(sc)
      setRules(rl)
      setDevices(dv)
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not load automation data' })
    }
  }

  usePolling(load, 15000)

  const create = async () => {
    if (!form.target_mac) {
      setNotice({ tone: 'warn', text: 'Select a device first.' })
      return
    }
    setBusy(true)
    try {
      const params =
        form.action === 'limit'
          ? { dl_limit_mbps: Number(form.dl) || null, ul_limit_mbps: Number(form.ul) || null }
          : form.action === 'priority'
            ? { priority: form.priority }
            : {}
      await api('/schedules', {
        method: 'POST',
        body: {
          name: form.name || `${form.action} schedule`,
          target_mac: form.target_mac,
          action: form.action,
          params,
          start_time: form.start_time,
          end_time: form.end_time,
          days: form.days,
        },
      })
      setOpen(false)
      setNotice({ tone: 'good', text: 'Schedule created. The engine checks every 15 seconds.' })
      await load()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not create schedule' })
    } finally {
      setBusy(false)
    }
  }

  const toggleSchedule = async (schedule: Schedule, enabled: boolean) => {
    await api(`/schedules/${schedule.id}`, { method: 'PATCH', body: { enabled } })
    await load()
  }

  const deleteSchedule = async (schedule: Schedule) => {
    await api(`/schedules/${schedule.id}`, { method: 'DELETE' })
    await load()
  }

  const runNow = async (schedule: Schedule) => {
    const res = await api<{ ok: boolean; message: string }>(`/schedules/${schedule.id}/run`, {
      method: 'POST',
    })
    setNotice({ tone: res.ok ? 'good' : 'warn', text: res.message })
    await load()
  }

  const toggleRule = async (rule: Rule, enabled: boolean) => {
    await api(`/rules/${rule.id}`, { method: 'PATCH', body: { enabled } })
    await load()
  }

  const deviceName = (mac: string) => devices.find((d) => d.mac === mac)?.name ?? mac

  return (
    <div className="space-y-6">
      {notice && (
        <Notice tone={notice.tone} onClose={() => setNotice(null)}>
          {notice.text}
        </Notice>
      )}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="p-4 xl:col-span-2">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">Weekly schedules</h2>
              <p className="text-[11px] text-slate-500">
                Time windows can cross midnight. Actions run through the router adapter.
              </p>
            </div>
            <button className="btn-primary !py-1.5" onClick={() => setOpen(true)}>
              <Plus size={14} /> New schedule
            </button>
          </div>
          {schedules.length === 0 ? (
            <Empty
              title="No schedules"
              message="Example: pause the kids' tablets at 21:00 and resume at 07:00."
              icon={<CalendarClock size={24} />}
            />
          ) : (
            <ul className="space-y-2">
              {schedules.map((schedule) => (
                <li key={schedule.id} className="rounded-xl border border-white/[0.06] bg-ink-800/40 p-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <p className="truncate text-xs font-medium text-slate-100">{schedule.name}</p>
                        <Badge tone="info">{schedule.action}</Badge>
                        {schedule.last_state === 'entered' && <Badge tone="warn">active window</Badge>}
                      </div>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        {deviceName(schedule.target_mac)} · {schedule.start_time} → {schedule.end_time} · last run{' '}
                        {schedule.last_run ? fmtDateTime(schedule.last_run) : 'never'}
                      </p>
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {DAYS.map((day, index) => (
                          <span
                            key={day}
                            className={`rounded px-1.5 py-0.5 text-[10px] ${
                              schedule.days.includes(index)
                                ? 'bg-accent/10 text-accent'
                                : 'bg-white/[0.02] text-slate-600'
                            }`}
                          >
                            {day}
                          </span>
                        ))}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <Toggle
                        checked={schedule.enabled}
                        onChange={(v) => void toggleSchedule(schedule, v)}
                      />
                      <button
                        className="rounded-lg border border-white/10 p-1.5 text-slate-400 hover:text-accent"
                        title="Run now"
                        onClick={() => void runNow(schedule)}
                      >
                        <Play size={13} />
                      </button>
                      <button
                        className="rounded-lg border border-white/10 p-1.5 text-slate-500 hover:text-rose-300"
                        title="Delete"
                        onClick={() => void deleteSchedule(schedule)}
                      >
                        <Trash2 size={13} />
                      </button>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card className="p-4">
          <h2 className="text-sm font-semibold text-slate-100">How it works</h2>
          <ul className="mt-2 space-y-1.5 text-[11px] leading-relaxed text-slate-400">
            <li>• The automation engine runs every 15 seconds.</li>
            <li>• When a window starts, the action is applied and logged.</li>
            <li>• When the window ends, pause/block/limit are reversed.</li>
            <li>• Failures appear in Security &amp; Alerts.</li>
            <li>• Rules are re-applied every 10 minutes.</li>
          </ul>
          <div className="mt-3 rounded-xl border border-white/[0.06] bg-ink-800/60 p-3 text-[11px] text-slate-400">
            <p className="flex items-center gap-1.5 text-slate-200">
              <Zap size={13} className="text-accent" /> {rules.filter((r) => r.enabled).length} active rules
            </p>
          </div>
        </Card>
      </div>

      <Section title="Persistent rules" subtitle="Limits, priorities and blocks that stay applied">
        <Card className="overflow-hidden">
          {rules.length === 0 ? (
            <div className="p-6">
              <Empty title="No persistent rules" message="Create limits from the Bandwidth page." />
            </div>
          ) : (
            <ul className="divide-y divide-white/[0.05]">
              {rules.map((rule) => (
                <li key={rule.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs text-slate-100">{rule.name}</p>
                    <p className="truncate text-[10px] text-slate-500">
                      {rule.kind} · {deviceName(rule.target_mac)} ·{' '}
                      {rule.last_applied ? `last applied ${fmtDateTime(rule.last_applied)}` : 'not applied yet'}
                      {rule.last_result ? ` · ${rule.last_result}` : ''}
                    </p>
                  </div>
                  <Badge tone={rule.enabled ? 'good' : 'neutral'}>{rule.enabled ? 'enabled' : 'paused'}</Badge>
                  <Toggle checked={rule.enabled} onChange={(v) => void toggleRule(rule, v)} />
                </li>
              ))}
            </ul>
          )}
        </Card>
      </Section>

      <Modal
        open={open}
        title="New weekly schedule"
        onClose={() => setOpen(false)}
        width="max-w-xl"
        footer={
          <>
            <button className="btn-ghost" onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button className="btn-primary" disabled={busy} onClick={create}>
              {busy ? <Spinner /> : <Check size={14} />} Create
            </button>
          </>
        }
      >
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label>
              <span className="label mb-1.5 block">Name</span>
              <input
                className="input"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="Kids bedtime"
              />
            </label>
            <label>
              <span className="label mb-1.5 block">Device</span>
              <select
                className="input"
                value={form.target_mac}
                onChange={(e) => setForm({ ...form, target_mac: e.target.value })}
              >
                <option value="">Select a device</option>
                {devices.map((d) => (
                  <option key={d.id} value={d.mac}>
                    {d.name} ({d.ip || d.mac})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label>
              <span className="label mb-1.5 block">Action</span>
              <select
                className="input"
                value={form.action}
                onChange={(e) => setForm({ ...form, action: e.target.value })}
              >
                {ACTIONS.map((a) => (
                  <option key={a.value} value={a.value}>
                    {a.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span className="label mb-1.5 flex items-center gap-1">
                <Clock size={11} /> Start
              </span>
              <input
                type="time"
                className="input"
                value={form.start_time}
                onChange={(e) => setForm({ ...form, start_time: e.target.value })}
              />
            </label>
            <label>
              <span className="label mb-1.5 block">End</span>
              <input
                type="time"
                className="input"
                value={form.end_time}
                onChange={(e) => setForm({ ...form, end_time: e.target.value })}
              />
            </label>
          </div>
          <div>
            <span className="label mb-1.5 block">Days</span>
            <div className="flex flex-wrap gap-1.5">
              {DAYS.map((day, index) => {
                const active = form.days.includes(index)
                return (
                  <button
                    key={day}
                    type="button"
                    onClick={() =>
                      setForm({
                        ...form,
                        days: active ? form.days.filter((d) => d !== index) : [...form.days, index].sort(),
                      })
                    }
                    className={`rounded-lg border px-2.5 py-1 text-[11px] ${
                      active
                        ? 'border-accent/40 bg-accent/10 text-accent'
                        : 'border-white/10 bg-white/[0.02] text-slate-500'
                    }`}
                  >
                    {day}
                  </button>
                )
              })}
            </div>
          </div>
          {form.action === 'limit' && (
            <div className="grid grid-cols-2 gap-3">
              <label>
                <span className="label mb-1.5 block">Download (Mbps)</span>
                <input
                  className="input"
                  type="number"
                  value={form.dl}
                  onChange={(e) => setForm({ ...form, dl: e.target.value })}
                />
              </label>
              <label>
                <span className="label mb-1.5 block">Upload (Mbps)</span>
                <input
                  className="input"
                  type="number"
                  value={form.ul}
                  onChange={(e) => setForm({ ...form, ul: e.target.value })}
                />
              </label>
            </div>
          )}
          {form.action === 'priority' && (
            <label className="block">
              <span className="label mb-1.5 block">Priority</span>
              <select
                className="input"
                value={form.priority}
                onChange={(e) => setForm({ ...form, priority: e.target.value })}
              >
                <option value="high">high</option>
                <option value="normal">normal</option>
                <option value="low">low</option>
              </select>
            </label>
          )}
          <p className="text-[11px] text-slate-500">
            Enforcement needs a router API. If the action cannot be applied, the run is logged as a warning and no
            fake state is shown.
          </p>
        </div>
      </Modal>
    </div>
  )
}
