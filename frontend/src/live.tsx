import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { api, wsUrl } from './api'
import type { Snapshot } from './types'

interface LiveState {
  snapshot: Snapshot | null
  connected: boolean
  refresh: () => Promise<void>
}

const LiveContext = createContext<LiveState>({
  snapshot: null,
  connected: false,
  refresh: async () => {},
})

export function LiveProvider({ children }: { children: React.ReactNode }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [connected, setConnected] = useState(false)
  const socketRef = useRef<WebSocket | null>(null)
  const retryRef = useRef<number>(0)

  const refresh = useCallback(async () => {
    try {
      const data = await api<Snapshot>('/network/snapshot')
      setSnapshot(data)
    } catch {
      /* the websocket will retry */
    }
  }, [])

  useEffect(() => {
    let closed = false
    let timer: ReturnType<typeof setTimeout> | undefined

    const connect = () => {
      if (closed) return
      try {
        const socket = new WebSocket(wsUrl())
        socketRef.current = socket
        socket.onopen = () => {
          setConnected(true)
          retryRef.current = 0
        }
        socket.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data)
            if (data.type === 'snapshot' || data.devices_total !== undefined) setSnapshot(data)
          } catch {
            /* ignore malformed frames */
          }
        }
        socket.onclose = () => {
          setConnected(false)
          if (closed) return
          retryRef.current = Math.min(retryRef.current + 1, 10)
          timer = setTimeout(connect, 800 * retryRef.current)
        }
        socket.onerror = () => socket.close()
      } catch {
        timer = setTimeout(connect, 2000)
      }
    }

    refresh()
    connect()
    return () => {
      closed = true
      if (timer) clearTimeout(timer)
      socketRef.current?.close()
    }
  }, [refresh])

  return (
    <LiveContext.Provider value={{ snapshot, connected, refresh }}>{children}</LiveContext.Provider>
  )
}

export function useLive() {
  return useContext(LiveContext)
}

export function usePolling(fn: () => void | Promise<void>, ms = 15000) {
  const saved = useRef(fn)
  saved.current = fn
  useEffect(() => {
    let active = true
    const run = () => {
      if (active) void saved.current()
    }
    run()
    const id = setInterval(run, ms)
    return () => {
      active = false
      clearInterval(id)
    }
  }, [ms])
}
