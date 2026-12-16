import { useEffect, useState } from 'react'
import { Route, Routes } from 'react-router-dom'
import { api } from './api'
import Layout from './components/Layout'
import { LiveProvider } from './live'
import Assistant from './pages/Assistant'
import Automation from './pages/Automation'
import Bandwidth from './pages/Bandwidth'
import Control from './pages/Control'
import Dashboard from './pages/Dashboard'
import Devices from './pages/Devices'
import Login from './pages/Login'
import Security from './pages/Security'
import SettingsPage from './pages/Settings'

type AuthState = 'loading' | 'ready' | 'login'

export default function App() {
  const [state, setState] = useState<AuthState>('loading')

  const check = async () => {
    try {
      const status = await api<{ auth_required: boolean; authenticated: boolean }>('/auth/status')
      setState(status.auth_required && !status.authenticated ? 'login' : 'ready')
    } catch {
      setState('login')
    }
  }

  useEffect(() => {
    void check()
    const onUnauthorized = () => setState('login')
    window.addEventListener('nmai:unauthorized', onUnauthorized)
    return () => window.removeEventListener('nmai:unauthorized', onUnauthorized)
  }, [])

  if (state === 'loading') {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <div className="flex flex-col items-center gap-3 text-slate-500">
          <span className="h-8 w-8 animate-spin rounded-full border-2 border-white/15 border-t-accent" />
          <p className="text-xs uppercase tracking-[0.2em]">Starting NetMind AI</p>
        </div>
      </div>
    )
  }

  if (state === 'login') {
    return <Login onSuccess={() => setState('ready')} />
  }

  return (
    <LiveProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<Dashboard />} />
          <Route path="/devices" element={<Devices />} />
          <Route path="/bandwidth" element={<Bandwidth />} />
          <Route path="/control" element={<Control />} />
          <Route path="/assistant" element={<Assistant />} />
          <Route path="/automation" element={<Automation />} />
          <Route path="/security" element={<Security />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Dashboard />} />
        </Route>
      </Routes>
    </LiveProvider>
  )
}
