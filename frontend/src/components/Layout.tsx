import {
  Activity,
  CalendarClock,
  LayoutDashboard,
  LogOut,
  Menu,
  MonitorSmartphone,
  Settings as SettingsIcon,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Wifi,
  X,
} from 'lucide-react'
import { useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { api, clearToken, fmtUptime } from '../api'
import { useLive } from '../live'
import type { Snapshot } from '../types'
import { Badge, Dot } from './ui'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/devices', label: 'Connected Devices', icon: MonitorSmartphone },
  { to: '/bandwidth', label: 'Bandwidth Monitor', icon: Activity },
  { to: '/control', label: 'Network Control', icon: SlidersHorizontal },
  { to: '/assistant', label: 'AI Assistant', icon: Sparkles },
  { to: '/automation', label: 'Automation & Schedules', icon: CalendarClock },
  { to: '/security', label: 'Security & Alerts', icon: ShieldAlert },
  { to: '/settings', label: 'Settings', icon: SettingsIcon },
]

const TITLES: Record<string, { title: string; subtitle: string }> = {
  '/': { title: 'Dashboard', subtitle: 'Live view of your home network' },
  '/devices': { title: 'Connected Devices', subtitle: 'Every device seen on your LAN' },
  '/bandwidth': { title: 'Bandwidth Monitor', subtitle: 'Usage, limits and priorities' },
  '/control': { title: 'Network Control', subtitle: 'Manual management and router capabilities' },
  '/assistant': { title: 'AI Assistant', subtitle: 'NetMind AI analyses measured facts' },
  '/automation': { title: 'Automation & Schedules', subtitle: 'Weekly rules and automatic limits' },
  '/security': { title: 'Security & Alerts', subtitle: 'Unknown devices and network events' },
  '/settings': { title: 'Settings', subtitle: 'Router, AI, notifications and backup' },
}

export default function Layout() {
  const { snapshot, connected } = useLive()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [modeBusy, setModeBusy] = useState(false)
  const location = useLocation()
  const meta = TITLES[location.pathname] ?? TITLES['/']

  const setMode = async (mode: 'manual' | 'assist') => {
    if (!snapshot || snapshot.mode === mode) return
    setModeBusy(true)
    try {
      await api('/settings', { method: 'PUT', body: { management_mode: mode } })
      window.dispatchEvent(new CustomEvent('nmai:mode', { detail: mode }))
    } finally {
      setModeBusy(false)
    }
  }

  const logout = async () => {
    try {
      await api('/auth/logout', { method: 'POST' })
    } catch {
      /* ignore */
    }
    clearToken()
    window.location.reload()
  }

  return (
    <div className="flex min-h-screen">
      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 w-64 shrink-0 border-r border-white/[0.06] bg-ink-950/95 backdrop-blur-xl transition-transform lg:static lg:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex h-16 items-center gap-2.5 px-5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-accent to-accent-blue shadow-glow">
            <Wifi size={18} className="text-ink-950" strokeWidth={2.5} />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-tight text-slate-50">NetMind AI</p>
            <p className="text-[10px] uppercase tracking-[0.22em] text-slate-500">Wi-Fi Manager</p>
          </div>
          <button
            className="ml-auto text-slate-500 hover:text-slate-200 lg:hidden"
            onClick={() => setMobileOpen(false)}
            aria-label="Close menu"
          >
            <X size={18} />
          </button>
        </div>

        <nav className="mt-2 space-y-0.5 px-3">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              onClick={() => setMobileOpen(false)}
              className={({ isActive }) =>
                `nav-item ${isActive ? 'nav-item-active' : ''}`
              }
            >
              <Icon size={17} strokeWidth={1.8} />
              <span className="truncate">{label}</span>
              {to === '/security' && snapshot && snapshot.unacked_alerts > 0 && (
                <span className="ml-auto rounded-full bg-rose-500/20 px-1.5 text-[10px] font-semibold text-rose-300">
                  {snapshot.unacked_alerts}
                </span>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="absolute inset-x-0 bottom-0 space-y-3 border-t border-white/[0.06] p-4">
          <div className="rounded-xl border border-white/[0.06] bg-ink-900/60 p-3">
            <div className="flex items-center justify-between">
              <span className="label">Agent</span>
              <span className="flex items-center gap-1.5 text-[10px] text-slate-400">
                <Dot tone={connected ? 'good' : 'warn'} pulse={connected} />
                {connected ? 'live' : 'reconnecting'}
              </span>
            </div>
            <p className="mt-1.5 truncate font-mono text-[11px] text-slate-400">
              {snapshot?.host_ip ?? 'no address'}
            </p>
            <p className="truncate text-[10px] text-slate-600">
              Gateway {snapshot?.gateway ?? 'unknown'}
            </p>
          </div>
          <button onClick={logout} className="nav-item w-full">
            <LogOut size={16} />
            Sign out
          </button>
        </div>
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-30 bg-ink-950/70 lg:hidden" onClick={() => setMobileOpen(false)} />
      )}

      {/* Main */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-white/[0.06] bg-ink-950/80 px-4 backdrop-blur-xl sm:px-6">
          <button
            className="rounded-lg border border-white/10 p-2 text-slate-400 hover:text-slate-100 lg:hidden"
            onClick={() => setMobileOpen(true)}
            aria-label="Open menu"
          >
            <Menu size={18} />
          </button>
          <div className="min-w-0">
            <h1 className="truncate text-sm font-semibold text-slate-100 sm:text-base">{meta.title}</h1>
            <p className="hidden truncate text-[11px] text-slate-500 sm:block">{meta.subtitle}</p>
          </div>

          <div className="ml-auto flex items-center gap-2 sm:gap-3">
            <StatusChip snapshot={snapshot} />
            <div className="hidden items-center rounded-xl border border-white/10 bg-ink-800/70 p-0.5 sm:flex">
              <button
                onClick={() => setMode('manual')}
                disabled={modeBusy}
                className={`rounded-[10px] px-2.5 py-1.5 text-[11px] font-medium transition ${
                  snapshot?.mode !== 'assist'
                    ? 'bg-white/[0.08] text-slate-100'
                    : 'text-slate-500 hover:text-slate-300'
                }`}
              >
                Manual
              </button>
              <button
                onClick={() => setMode('assist')}
                disabled={modeBusy}
                className={`flex items-center gap-1 rounded-[10px] px-2.5 py-1.5 text-[11px] font-medium transition ${
                  snapshot?.mode === 'assist'
                    ? 'bg-accent/15 text-accent'
                    : 'text-slate-500 hover:text-slate-300'
                }`}
              >
                <Sparkles size={12} /> AI Assist
              </button>
            </div>
          </div>
        </header>

        <main className="min-w-0 flex-1 overflow-x-hidden px-4 py-5 sm:px-6 sm:py-6">
          <div className="mx-auto max-w-[1500px]">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}

function StatusChip({ snapshot }: { snapshot: Snapshot | null }) {
  if (!snapshot) {
    return (
      <span className="pill border-white/10 bg-white/[0.04] text-slate-400">
        <Dot tone="idle" /> loading
      </span>
    )
  }
  const online = snapshot.connection === 'online'
  return (
    <div className="flex items-center gap-2">
      <Badge tone={online ? 'good' : 'bad'}>
        <Dot tone={online ? 'good' : 'bad'} pulse={online} />
        {online ? 'Online' : 'Offline'}
      </Badge>
      <span className="hidden font-mono text-[11px] text-slate-500 md:inline">
        up {fmtUptime(snapshot.uptime_s)}
      </span>
    </div>
  )
}
