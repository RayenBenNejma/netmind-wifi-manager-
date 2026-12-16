import {
  Bot,
  Check,
  MessageSquarePlus,
  Send,
  Sparkles,
  Trash2,
  X,
  ShieldAlert,
  History,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmtDateTime } from '../api'
import { Badge, Card, Empty, Notice, Spinner } from '../components/ui'
import { useLive } from '../live'
import type { AIAction, ChatMessage, Conversation } from '../types'

const SUGGESTIONS = [
  'Which device is consuming the most internet?',
  'Why is my Wi-Fi slow?',
  'Optimize my home network.',
  'Give my PC higher priority.',
  'Limit my TV to 5 Mbps.',
  'Show me suspicious devices.',
  'Tell me how much internet I used today.',
]

interface ChatResponse {
  conversation_id: number
  message: ChatMessage
  engine: string
  proposed_actions: { id: number; tool: string; rationale: string }[]
  error: string
}

export default function Assistant() {
  const { snapshot } = useLive()
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [conversationId, setConversationId] = useState<number | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [pending, setPending] = useState<AIAction[]>([])
  const [history, setHistory] = useState<AIAction[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [engine, setEngine] = useState('')
  const [notice, setNotice] = useState<{ tone: 'info' | 'warn' | 'bad' | 'good'; text: string } | null>(null)
  const [status, setStatus] = useState<{ configured: boolean; provider: string; mode: string } | null>(null)
  const endRef = useRef<HTMLDivElement>(null)

  const loadSidebar = async () => {
    try {
      const [convs, acts, hist, st] = await Promise.all([
        api<Conversation[]>('/ai/conversations'),
        api<AIAction[]>('/ai/actions?status=proposed'),
        api<AIAction[]>('/ai/actions?limit=20'),
        api<{ configured: boolean; provider: string; mode: string }>('/ai/status'),
      ])
      setConversations(convs)
      setPending(acts)
      setHistory(hist)
      setStatus(st)
    } catch {
      /* ignore */
    }
  }

  useEffect(() => {
    void loadSidebar()
  }, [])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, sending])

  const openConversation = async (id: number) => {
    setConversationId(id)
    try {
      const data = await api<{ messages: ChatMessage[] }>(`/ai/conversations/${id}`)
      setMessages(data.messages.filter((m) => m.role === 'user' || m.role === 'assistant'))
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Could not load conversation' })
    }
  }

  const newConversation = () => {
    setConversationId(null)
    setMessages([])
    setEngine('')
  }

  const send = async (text?: string) => {
    const message = (text ?? input).trim()
    if (!message || sending) return
    setInput('')
    setSending(true)
    setNotice(null)
    const localUser: ChatMessage = { role: 'user', content: message, ts: new Date().toISOString() }
    setMessages((prev) => [...prev, localUser])
    try {
      const res = await api<ChatResponse>('/ai/chat', {
        method: 'POST',
        body: { message, conversation_id: conversationId },
      })
      setConversationId(res.conversation_id)
      setMessages((prev) => [...prev, res.message])
      setEngine(res.engine)
      if (res.error) setNotice({ tone: 'warn', text: `Provider error: ${res.error}` })
      await loadSidebar()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'The assistant failed' })
    } finally {
      setSending(false)
    }
  }

  const decide = async (action: AIAction, approve: boolean) => {
    try {
      const res = await api<{ ok: boolean; message: string }>(
        `/ai/actions/${action.id}/${approve ? 'approve' : 'reject'}`,
        { method: 'POST' },
      )
      setNotice({ tone: res.ok ? 'good' : 'warn', text: res.message })
      await loadSidebar()
    } catch (err) {
      setNotice({ tone: 'bad', text: err instanceof Error ? err.message : 'Action failed' })
    }
  }

  const deleteConversation = async (id: number) => {
    await api(`/ai/conversations/${id}`, { method: 'DELETE' })
    if (conversationId === id) newConversation()
    await loadSidebar()
  }

  return (
    <div className="space-y-4">
      {notice && (
        <Notice tone={notice.tone} onClose={() => setNotice(null)}>
          {notice.text}
        </Notice>
      )}

      {!status?.configured && (
        <Notice tone="info">
          No AI provider key is configured. The built-in rule engine answers with measured facts. Add a key in{' '}
          <Link to="/settings" className="underline decoration-dotted">
            Settings → AI
          </Link>{' '}
          to enable free-form answers.
        </Notice>
      )}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-4">
        <Card className="flex min-h-[560px] flex-col xl:col-span-3">
          <div className="flex items-center justify-between border-b border-white/[0.06] px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-accent/10 text-accent">
                <Sparkles size={16} />
              </span>
              <div>
                <h2 className="text-sm font-semibold text-slate-100">NetMind AI Assistant</h2>
                <p className="text-[10px] text-slate-500">
                  {status?.mode === 'assist' ? 'AI Assist · proposals need approval' : 'Manual mode · read-only advice'}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              {engine && <Badge tone={engine === 'rules' ? 'neutral' : 'accent'}>{engine}</Badge>}
              <button className="btn-ghost !px-2 !py-1.5" onClick={newConversation} title="New conversation">
                <MessageSquarePlus size={14} /> New
              </button>
            </div>
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4" style={{ maxHeight: 'calc(100vh - 320px)' }}>
            {messages.length === 0 && (
              <div className="flex h-full flex-col items-center justify-center gap-4 text-center">
                <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-accent/20 bg-accent/[0.06] text-accent">
                  <Bot size={22} />
                </div>
                <div>
                  <p className="text-sm font-medium text-slate-200">Ask about your measured network</p>
                  <p className="mt-1 max-w-md text-xs text-slate-500">
                    The assistant only uses real facts from this network. It marks assumptions and asks for
                    approval before any change.
                  </p>
                </div>
                <div className="flex max-w-2xl flex-wrap justify-center gap-1.5">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      onClick={() => void send(s)}
                      className="rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-[11px] text-slate-400 transition hover:border-accent/30 hover:text-accent"
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((message, index) => (
              <div
                key={message.id ?? `m-${index}`}
                className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                <div
                  className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                    message.role === 'user'
                      ? 'bg-accent-blue/20 text-slate-100'
                      : 'border border-white/[0.06] bg-ink-800/70 text-slate-300'
                  }`}
                >
                  {message.content}
                </div>
              </div>
            ))}
            {sending && (
              <div className="flex items-center gap-2 text-[11px] text-slate-500">
                <Spinner size={12} /> Analysing measured network data…
              </div>
            )}
            <div ref={endRef} />
          </div>

          <div className="border-t border-white/[0.06] p-3">
            <form
              onSubmit={(e) => {
                e.preventDefault()
                void send()
              }}
              className="flex items-end gap-2"
            >
              <textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    void send()
                  }
                }}
                rows={1}
                placeholder="Ask NetMind AI…"
                className="input max-h-32 min-h-[42px] resize-none"
              />
              <button className="btn-primary h-[42px] px-4" disabled={sending || !input.trim()}>
                <Send size={15} />
              </button>
            </form>
            <p className="mt-1.5 text-[10px] text-slate-600">
              The assistant cannot change passwords, DNS, firewall settings or disconnect your router.
            </p>
          </div>
        </Card>

        <div className="space-y-4">
          <Card className="p-4">
            <div className="mb-2 flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-100">Pending actions</h3>
              <Badge tone={pending.length ? 'warn' : 'neutral'}>{pending.length}</Badge>
            </div>
            {pending.length === 0 ? (
              <p className="text-[11px] text-slate-500">AI proposals appear here for approval.</p>
            ) : (
              <ul className="space-y-2.5">
                {pending.map((action) => (
                  <li key={action.id} className="rounded-xl border border-amber-400/20 bg-amber-400/[0.04] p-3">
                    <p className="font-mono text-[10px] uppercase tracking-wide text-amber-300">
                      {action.tool.replace(/_/g, ' ')}
                    </p>
                    <p className="mt-1 text-[11px] text-slate-300">{action.rationale}</p>
                    <pre className="mt-1.5 overflow-x-auto rounded-lg bg-ink-950/60 p-1.5 text-[10px] text-slate-500">
                      {JSON.stringify(action.args, null, 1)}
                    </pre>
                    <div className="mt-2 flex gap-1.5">
                      <button className="btn-primary !px-2 !py-1 text-[11px]" onClick={() => void decide(action, true)}>
                        <Check size={12} /> Approve
                      </button>
                      <button className="btn-ghost !px-2 !py-1 text-[11px]" onClick={() => void decide(action, false)}>
                        <X size={12} /> Reject
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {snapshot?.mode !== 'assist' && pending.length > 0 && (
              <p className="mt-3 flex gap-1.5 text-[10px] text-amber-300/80">
                <ShieldAlert size={12} className="mt-0.5 shrink-0" /> Manual mode blocks AI execution. Switch to AI
                Assist to approve.
              </p>
            )}
          </Card>

          <Card className="p-4">
            <h3 className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-slate-100">
              <History size={14} className="text-slate-500" /> Action history
            </h3>
            {history.length === 0 ? (
              <Empty title="No actions yet" />
            ) : (
              <ul className="space-y-2">
                {history.slice(0, 8).map((action) => (
                  <li key={action.id} className="border-b border-white/[0.04] pb-2 last:border-0">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono text-[10px] text-slate-300">
                        {action.tool}
                      </span>
                      <span
                        className={`text-[10px] ${
                          action.status === 'executed'
                            ? 'text-emerald-400'
                            : action.status === 'failed'
                              ? 'text-rose-400'
                              : action.status === 'rejected'
                                ? 'text-slate-500'
                                : 'text-amber-300'
                        }`}
                      >
                        {action.status}
                      </span>
                    </div>
                    <p className="truncate text-[10px] text-slate-600">{fmtDateTime(action.ts)}</p>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card className="p-4">
            <h3 className="mb-2 text-sm font-semibold text-slate-100">Conversations</h3>
            {conversations.length === 0 ? (
              <p className="text-[11px] text-slate-500">No saved conversations.</p>
            ) : (
              <ul className="space-y-1">
                {conversations.map((conv) => (
                  <li key={conv.id} className="group flex items-center gap-1">
                    <button
                      onClick={() => void openConversation(conv.id)}
                      className={`min-w-0 flex-1 truncate rounded-lg px-2 py-1.5 text-left text-[11px] ${
                        conv.id === conversationId
                          ? 'bg-white/[0.06] text-slate-100'
                          : 'text-slate-400 hover:bg-white/[0.03]'
                      }`}
                    >
                      {conv.title}
                    </button>
                    <button
                      onClick={() => void deleteConversation(conv.id)}
                      className="rounded p-1 text-slate-600 opacity-0 transition hover:text-rose-400 group-hover:opacity-100"
                      aria-label="Delete conversation"
                    >
                      <Trash2 size={12} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  )
}
