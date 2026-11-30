import { useEffect, useRef, useState } from 'react'

type Msg = { role: 'user' | 'assistant' | 'error'; text: string }

const STARTERS = [
  'What is ReliefNet?',
  "What's happening in the simulation right now?",
  'Which zone needs help most?',
  'Explain the fairness score',
  'How do the agents coordinate?',
]

const WELCOME: Msg = {
  role: 'assistant',
  text: "Hi! I'm the ReliefNet Assistant. I know this project inside out — the agents, the metrics, the dashboard — and I can see the live simulation. Ask me anything, or tap a suggestion below.",
}

export default function ChatPanel(props: { api: string; sid: string; tick?: number | null; simActive: boolean; health: any }) {
  const [open, setOpen] = useState(false)
  const [msgs, setMsgs] = useState<Msg[]>([WELCOME])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const listRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const online = !!props.health?.online
  const provider = props.health?.llm?.provider

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight
  }, [msgs, sending, open])
  useEffect(() => { if (open) inputRef.current?.focus() }, [open ])

  const send = async (text?: string) => {
    const q = (text ?? input).trim()
    if (!q || sending) return
    const history = msgs.slice(-6).map(m => ({ role: m.role === 'user' ? 'user' : 'assistant', content: m.text }))
    setMsgs(m => [...m, { role: 'user', text: q }])
    setInput('')
    setSending(true)
    try {
      const r = await fetch(`${props.api}/chat`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: q, simulation_id: props.sid || undefined, history }),
      })
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      const j = await r.json()
      setMsgs(m => [...m, { role: 'assistant', text: String(j.reply || '…') }])
    } catch {
      setMsgs(m => [...m, { role: 'error', text: 'Sorry — I could not reach the backend just now. It may be waking up; please try again in a few seconds.' }])
    } finally { setSending(false) }
  }

  return <>
    {/* Floating chat button */}
    {!open && <button
      onClick={() => setOpen(true)}
      aria-label="Open ReliefNet Assistant chat"
      className="fixed bottom-5 right-5 flex items-center gap-2 rounded-full bg-gradient-to-r from-blue-600 to-purple-600 px-4 py-3 text-white font-semibold shadow-xl transition-all duration-150 hover:brightness-110 active:scale-95"
      style={{ zIndex: 1500 }}
    >
      <span className="relative flex items-center justify-center">
        <span className="text-xl leading-none">💬</span>
        {online && <span className="chat-fab-ring absolute inset-0 rounded-full" />}
        <span className={`absolute -right-1.5 -top-1.5 h-2.5 w-2.5 rounded-full border border-white ${online ? 'bg-emerald-400' : 'bg-amber-400'}`} />
      </span>
      <span className="text-sm">Ask ReliefNet</span>
    </button>}

    {/* Slide-in panel */}
    {open && <div
      className="chat-in fixed bottom-3 right-3 sm:bottom-5 sm:right-5 flex flex-col overflow-hidden rounded-2xl bg-white shadow-2xl border border-slate-200"
      style={{ zIndex: 1500, width: 'min(400px, calc(100vw - 24px))', height: 'min(580px, calc(100dvh - 90px))' }}
    >
      {/* Header */}
      <div className="bg-slate-900 text-white px-4 py-3 shrink-0">
        <div className="flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-full bg-gradient-to-br from-blue-500 to-purple-600 text-lg">🤖</span>
          <div className="min-w-0 flex-1">
            <div className="font-bold leading-tight">ReliefNet Assistant</div>
            <div className="flex items-center gap-1.5 text-[11px] text-slate-300">
              <span className={`h-2 w-2 rounded-full ${online ? 'bg-emerald-400' : 'bg-amber-400 animate-pulse'}`} />
              <span className="truncate">{online ? `Online${provider ? ` • ${provider}` : ''}` : 'Backend offline / waking up'}</span>
            </div>
          </div>
          <button onClick={() => setOpen(false)} aria-label="Close chat" className="rounded-lg px-2 py-1 text-slate-300 transition hover:bg-slate-700 hover:text-white active:scale-95">✕</button>
        </div>
        {props.simActive && props.tick != null
          ? <div className="mt-2 inline-block rounded-full bg-blue-600/30 border border-blue-400/40 px-2 py-0.5 text-[11px] text-blue-100">● Live context: Tick {props.tick} — answers use the current simulation</div>
          : <div className="mt-2 inline-block rounded-full bg-slate-700 px-2 py-0.5 text-[11px] text-slate-300">No live simulation yet — I can still answer project questions</div>}
      </div>

      {/* Messages */}
      <div ref={listRef} className="flex-1 overflow-y-auto bg-slate-50 px-3 py-3 space-y-3">
        {msgs.map((m, i) => m.role === 'user'
          ? <div key={i} className="flex items-end justify-end gap-2">
              <div className="max-w-[80%] rounded-2xl rounded-br-md bg-blue-600 px-3.5 py-2.5 text-sm text-white shadow-sm whitespace-pre-wrap">{m.text}</div>
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-700 text-[10px] font-bold text-white">YOU</span>
            </div>
          : <div key={i} className="flex items-end gap-2">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-blue-500 to-purple-600 text-sm">🤖</span>
              <div className={`max-w-[80%] rounded-2xl rounded-bl-md px-3.5 py-2.5 text-sm shadow-sm whitespace-pre-wrap ${m.role === 'error' ? 'bg-red-50 border border-red-200 text-red-800' : 'bg-white border border-slate-200 text-slate-800'}`}>
                {m.role === 'error' && <div className="text-[10px] font-bold uppercase tracking-wide text-red-500 mb-0.5">Connection problem</div>}
                {m.text}
              </div>
            </div>)}
        {sending && <div className="flex items-end gap-2">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-blue-500 to-purple-600 text-sm">🤖</span>
          <div className="rounded-2xl rounded-bl-md bg-white border border-slate-200 px-3.5 py-3 shadow-sm">
            <span className="typing-dots flex gap-1"><span /><span /><span /></span>
          </div>
        </div>}
      </div>

      {/* Starter chips */}
      {msgs.length <= 1 && <div className="shrink-0 bg-slate-50 px-3 pb-2">
        <div className="flex flex-wrap gap-1.5">
          {STARTERS.map(s => <button key={s} onClick={() => send(s)} disabled={sending}
            className="rounded-full border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-800 transition hover:bg-blue-100 active:scale-95 disabled:opacity-50">{s}</button>)}
        </div>
      </div>}

      {/* Input */}
      <div className="shrink-0 border-t border-slate-200 bg-white px-3 py-2.5">
        <div className="flex items-center gap-2">
          <input
            ref={inputRef}
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') send() }}
            placeholder="Ask about the project or the live simulation…"
            className="flex-1 min-w-0 rounded-full border border-slate-300 px-3.5 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-200"
          />
          <button
            onClick={() => send()}
            disabled={sending || !input.trim()}
            aria-label="Send message"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-blue-600 text-white shadow transition hover:brightness-110 active:scale-95 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {sending
              ? <span className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
              : <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M3.4 20.4 21.8 12 3.4 3.6l-.01 6.53L14 12 3.39 13.87z" /></svg>}
          </button>
        </div>
        <div className="mt-1 text-center text-[10px] text-slate-400">Free LLM (Gemini / OpenRouter) with rule-based offline fallback</div>
      </div>
    </div>}
  </>
}
