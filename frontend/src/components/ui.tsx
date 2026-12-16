import { X } from 'lucide-react'
import type { ReactNode } from 'react'

export function Card({
  children,
  className = '',
  hover = false,
}: {
  children: ReactNode
  className?: string
  hover?: boolean
}) {
  return <div className={`card ${hover ? 'card-hover' : ''} ${className}`}>{children}</div>
}

export function Section({
  title,
  subtitle,
  action,
  children,
}: {
  title: string
  subtitle?: string
  action?: ReactNode
  children: ReactNode
}) {
  return (
    <section className="animate-rise">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-100">{title}</h2>
          {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}

export function Stat({
  label,
  value,
  unit,
  hint,
  icon,
  tone = 'default',
}: {
  label: string
  value: ReactNode
  unit?: string
  hint?: string
  icon?: ReactNode
  tone?: 'default' | 'good' | 'warn' | 'bad' | 'accent'
}) {
  const toneClass = {
    default: 'text-slate-50',
    good: 'text-emerald-300',
    warn: 'text-amber-300',
    bad: 'text-rose-300',
    accent: 'text-accent',
  }[tone]
  return (
    <div className="card card-hover p-4">
      <div className="flex items-start justify-between">
        <span className="label">{label}</span>
        {icon && <span className="text-slate-500">{icon}</span>}
      </div>
      <div className="mt-2 flex items-baseline gap-1.5">
        <span className={`font-mono text-2xl font-medium tracking-tight ${toneClass}`}>{value}</span>
        {unit && <span className="text-xs text-slate-500">{unit}</span>}
      </div>
      {hint && <p className="mt-1 truncate text-[11px] text-slate-500">{hint}</p>}
    </div>
  )
}

const TONES: Record<string, string> = {
  neutral: 'border-white/10 bg-white/[0.04] text-slate-300',
  good: 'border-emerald-400/25 bg-emerald-400/10 text-emerald-300',
  warn: 'border-amber-400/25 bg-amber-400/10 text-amber-300',
  bad: 'border-rose-400/25 bg-rose-400/10 text-rose-300',
  info: 'border-sky-400/25 bg-sky-400/10 text-sky-300',
  accent: 'border-accent/25 bg-accent/10 text-accent',
}

export function Badge({
  children,
  tone = 'neutral',
  className = '',
}: {
  children: ReactNode
  tone?: keyof typeof TONES
  className?: string
}) {
  return <span className={`pill ${TONES[tone]} ${className}`}>{children}</span>
}

export function Dot({ tone = 'good', pulse = false }: { tone?: 'good' | 'warn' | 'bad' | 'idle'; pulse?: boolean }) {
  const color = {
    good: 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.9)]',
    warn: 'bg-amber-400 shadow-[0_0_8px_rgba(251,191,36,0.8)]',
    bad: 'bg-rose-400 shadow-[0_0_8px_rgba(251,113,133,0.8)]',
    idle: 'bg-slate-500',
  }[tone]
  return <span className={`inline-block h-2 w-2 rounded-full ${color} ${pulse ? 'animate-pulseSoft' : ''}`} />
}

export function Toggle({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean
  onChange: (v: boolean) => void
  label?: string
  disabled?: boolean
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`inline-flex items-center gap-2.5 disabled:opacity-40`}
      aria-pressed={checked}
      aria-label={label}
    >
      <span
        className={`relative h-6 w-11 rounded-full border transition-colors ${
          checked ? 'border-accent/60 bg-accent/30' : 'border-white/10 bg-ink-700'
        }`}
      >
        <span
          className={`absolute top-0.5 h-4.5 w-4.5 rounded-full transition-all ${
            checked ? 'left-[22px] bg-accent' : 'left-0.5 bg-slate-400'
          }`}
          style={{ height: 18, width: 18 }}
        />
      </span>
      {label && <span className="text-sm text-slate-300">{label}</span>}
    </button>
  )
}

export function Modal({
  open,
  title,
  children,
  onClose,
  footer,
  width = 'max-w-lg',
}: {
  open: boolean
  title: string
  children: ReactNode
  onClose: () => void
  footer?: ReactNode
  width?: string
}) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-ink-950/80 backdrop-blur-sm" onClick={onClose} />
      <div className={`card relative z-10 w-full ${width} animate-rise p-5`}>
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-100">{title}</h3>
          <button className="text-slate-500 hover:text-slate-200" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>
        <div className="text-sm text-slate-300">{children}</div>
        {footer && <div className="mt-5 flex justify-end gap-2">{footer}</div>}
      </div>
    </div>
  )
}

export function Empty({ title, message, icon }: { title: string; message?: string; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-white/10 px-6 py-12 text-center">
      <div className="text-slate-600">{icon}</div>
      <p className="text-sm font-medium text-slate-300">{title}</p>
      {message && <p className="max-w-md text-xs text-slate-500">{message}</p>}
    </div>
  )
}

export function Notice({
  tone = 'info',
  children,
  onClose,
}: {
  tone?: 'info' | 'warn' | 'bad' | 'good'
  children: ReactNode
  onClose?: () => void
}) {
  const styles = {
    info: 'border-sky-400/20 bg-sky-400/[0.07] text-sky-200',
    warn: 'border-amber-400/20 bg-amber-400/[0.07] text-amber-200',
    bad: 'border-rose-400/25 bg-rose-400/[0.08] text-rose-200',
    good: 'border-emerald-400/20 bg-emerald-400/[0.07] text-emerald-200',
  }[tone]
  return (
    <div className={`flex items-start justify-between gap-3 rounded-xl border px-3.5 py-2.5 text-xs ${styles}`}>
      <div>{children}</div>
      {onClose && (
        <button onClick={onClose} className="opacity-60 hover:opacity-100" aria-label="Dismiss">
          <X size={14} />
        </button>
      )}
    </div>
  )
}

export function Spinner({ size = 16 }: { size?: number }) {
  return (
    <span
      className="inline-block animate-spin rounded-full border-2 border-white/20 border-t-accent"
      style={{ width: size, height: size }}
    />
  )
}
