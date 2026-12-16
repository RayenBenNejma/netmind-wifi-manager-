import { Wifi } from 'lucide-react'
import { useState } from 'react'
import { api, setToken } from '../api'
import { Notice } from '../components/ui'

export default function Login({ onSuccess }: { onSuccess: () => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const res = await api<{ token: string }>('/auth/login', {
        method: 'POST',
        body: { username, password },
      })
      setToken(res.token)
      onSuccess()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign-in failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center gap-3">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-accent to-accent-blue shadow-glow">
            <Wifi size={22} className="text-ink-950" strokeWidth={2.5} />
          </div>
          <div className="text-center">
            <h1 className="text-lg font-semibold text-slate-100">NetMind AI</h1>
            <p className="text-xs text-slate-500">Smart home Wi-Fi manager</p>
          </div>
        </div>

        <form onSubmit={submit} className="card space-y-4 p-5">
          <div>
            <label className="label mb-1.5 block">Username</label>
            <input
              className="input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              required
            />
          </div>
          <div>
            <label className="label mb-1.5 block">Password</label>
            <input
              className="input"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </div>
          {error && <Notice tone="bad">{error}</Notice>}
          <button className="btn-primary w-full" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
          <p className="text-center text-[11px] text-slate-600">
            Local account. Credentials stay on this computer.
          </p>
        </form>
      </div>
    </div>
  )
}
