import { useEffect, useRef, useState } from 'react'
import { MapContainer, TileLayer, CircleMarker, Circle, Popup, Marker } from 'react-leaflet'
import { divIcon } from 'leaflet'
import { LineChart, Line, XAxis, YAxis, Tooltip, Legend, ResponsiveContainer, BarChart, Bar } from 'recharts'
import ChatPanel from './ChatPanel'

const API = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '')
const WS_API = API.replace(/^http/, 'ws')
const TARGET_TICKS = 30
const ZONE_CENTERS: [number, number][] = [[24.8608, 67.0011], [24.87, 66.99], [24.84, 67.13], [24.92, 67.10], [24.99, 67.06]]

const criticalIcon = divIcon({ className: '', html: '<div class="pulse-dot"></div>', iconSize: [18, 18], iconAnchor: [9, 9] })
const hospitalIcon = divIcon({ className: '', html: '<div class="map-badge hospital-badge">✚</div>', iconSize: [26, 26], iconAnchor: [13, 13] })
const depotIcon = divIcon({ className: '', html: '<div class="map-badge depot-badge">▣</div>', iconSize: [26, 26], iconAnchor: [13, 13] })

const AGENT_BADGE: Record<string, string> = {
  coordinator: 'bg-purple-100 text-purple-800',
  rescue: 'bg-red-100 text-red-800',
  supply: 'bg-sky-100 text-sky-800',
  hospital: 'bg-emerald-100 text-emerald-800',
  monitor: 'bg-indigo-100 text-indigo-800',
  system: 'bg-slate-200 text-slate-700',
  human: 'bg-amber-100 text-amber-800',
  llm: 'bg-amber-100 text-amber-800',
}

// Friendly names shown in the activity feed, so anyone can tell who is talking.
const AGENT_LABEL: Record<string, string> = {
  coordinator: 'Coordinator (team leader)',
  rescue: 'Rescue team',
  supply: 'Supply team',
  hospital: 'Hospital team',
  monitor: 'Checker',
  human: 'You (human)',
  system: 'System',
  llm: 'AI brain',
}

type Toast = { id: number; kind: 'success' | 'error' | 'info'; text: string }

function Spinner() {
  return <span className="inline-block h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-white/40 border-t-white" />
}

function ActionButton(props: {
  busy: boolean; flash?: string; label: string; workingLabel: string; successLabel?: string
  className?: string; onClick: () => void; disabled?: boolean
}) {
  const colorCls = props.flash === 'success' ? 'bg-emerald-500 text-white' : props.flash === 'error' ? 'bg-red-500 text-white' : (props.className || 'bg-slate-600 text-white')
  return (
    <button
      disabled={props.busy || props.disabled}
      onClick={props.onClick}
      className={`${colorCls} rounded-lg px-3 py-2 font-medium shadow-sm transition-all duration-150 hover:brightness-110 active:scale-95 disabled:cursor-not-allowed disabled:opacity-60`}
    >
      {props.busy
        ? <span className="flex items-center justify-center gap-2"><Spinner />{props.workingLabel}</span>
        : props.flash === 'success' ? <span>✓ {props.successLabel || props.label}</span>
        : props.flash === 'error' ? <span>✕ {props.label}</span>
        : props.label}
    </button>
  )
}

export default function App() {
  const [sid, setSid] = useState(''); const [state, setState] = useState<any>(null); const [running, setRunning] = useState(false)
  const [pop, setPop] = useState(120); const [flood, setFlood] = useState(0.35); const [mode, setMode] = useState('reliefnet'); const [speed, setSpeed] = useState(1)
  const [compare, setCompare] = useState<any>(null); const [health, setHealth] = useState<any>(null)
  const [busy, setBusy] = useState<string | null>(null); const [flash, setFlash] = useState<Record<string, string>>({})
  const [toasts, setToasts] = useState<Toast[]>([]); const [playBusy, setPlayBusy] = useState(false)
  const [deltas, setDeltas] = useState<any>({})
  const timer = useRef<any>(null); const inFlight = useRef(false); const busyRef = useRef<string | null>(null)
  const createdRef = useRef(false); const pendingToastRef = useRef<string | null>(null); const prevM = useRef<any>(null)
  const feedRef = useRef<HTMLDivElement>(null); const toastId = useRef(0)

  const pushToast = (kind: Toast['kind'], text: string) => {
    const id = ++toastId.current
    setToasts(t => [...t.slice(-3), { id, kind, text }])
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), 4200)
  }
  const beginAction = (key: string) => { if (busyRef.current) return false; busyRef.current = key; setBusy(key); return true }
  const endAction = (key: string, ok: boolean) => {
    busyRef.current = null; setBusy(null)
    setFlash(f => ({ ...f, [key]: ok ? 'success' : 'error' }))
    setTimeout(() => setFlash(f => { const n = { ...f }; delete n[key]; return n }), 1200)
  }
  const post = async (path: string, body?: any) => {
    const r = await fetch(`${API}${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: body !== undefined ? JSON.stringify(body) : undefined })
    if (!r.ok) throw new Error(`HTTP ${r.status}`)
    return r.json()
  }

  // ---- Backend health (poll every 30s) ----
  useEffect(() => {
    let alive = true
    const check = async () => {
      try {
        const c = new AbortController(); const t = setTimeout(() => c.abort(), 8000)
        const r = await fetch(`${API}/health`, { signal: c.signal }); clearTimeout(t)
        if (!r.ok) throw new Error('bad')
        const j = await r.json(); if (alive) setHealth({ online: true, ...j })
      } catch { if (alive) setHealth({ online: false }) }
    }
    check(); const iv = setInterval(check, 30000)
    return () => { alive = false; clearInterval(iv) }
  }, [])

  // ---- Actions (all with busy / flash / toast feedback) ----
  const createSim = async () => {
    if (!beginAction('create')) return
    try {
      let j
      try { j = await post('/simulations', { population: pop, flood_intensity: flood, mode }) }
      catch {
        pushToast('info', 'Backend not reachable — it may be waking up, retrying…')
        await new Promise(r => setTimeout(r, 1800))
        j = await post('/simulations', { population: pop, flood_intensity: flood, mode })
      }
      setSid(j.id); setState(j); setRunning(false); setCompare(null); prevM.current = null; setDeltas({})
      endAction('create', true)
      pushToast('success', `New simulation created — ${j.metrics?.waiting ?? pop} people waiting, mode: ${j.mode}`)
    } catch { endAction('create', false); pushToast('error', 'Could not create simulation — backend unreachable. It may be waking up; try again in a few seconds.') }
  }
  useEffect(() => { if (!createdRef.current) { createdRef.current = true; createSim() } }, [])

  const stepToast = (j: any, prefix: string) => {
    if (j.pending_decision) pushToast('info', `${prefix} — simulation paused: your decision is needed below`)
    else if (j.mode === 'reliefnet' && j.coordination?.last_coordination_tick === j.tick) pushToast('success', `${prefix} — LLM coordination ran on tick ${j.tick}`)
    else pushToast('success', `${prefix} — fast rule tick`)
  }
  const doStep = async () => {
    if (!sid || !beginAction('step')) return
    try { const j = await post(`/simulations/${sid}/step`); setState(j); endAction('step', true); stepToast(j, `Tick ${j.tick} complete`) }
    catch { endAction('step', false); pushToast('error', 'Step failed — backend not reachable.') }
  }
  const doBatch = async () => {
    if (!sid || !beginAction('batch')) return
    try { const j = await post(`/simulations/${sid}/steps`, { ticks: 3 }); setState(j); endAction('batch', true); stepToast(j, `Advanced to tick ${j.tick} (3 ticks)`) }
    catch { endAction('batch', false); pushToast('error', 'Batch step failed — backend not reachable.') }
  }
  const doStart = async () => {
    if (!sid) return
    if (state?.pending_decision) { pushToast('error', 'Waiting for your decision — approve or reject below to continue.'); return }
    if (!beginAction('start')) return
    try { const j = await post(`/simulations/${sid}/start`); setState(j); setRunning(true); endAction('start', true); pushToast('success', `Simulation running — LLM coordination at tick ${j.coordination?.next_coordination_tick}`) }
    catch { endAction('start', false); pushToast('error', 'Could not start — backend not reachable.') }
  }
  const doPause = async () => {
    setRunning(false)
    if (!sid || !beginAction('pause')) return
    try { const j = await post(`/simulations/${sid}/pause`); setState(j); endAction('pause', true); pushToast('info', `Paused at tick ${j.tick}`) }
    catch { endAction('pause', false); pushToast('error', 'Pause failed — backend not reachable.') }
  }
  const doReset = async () => {
    setRunning(false)
    if (!sid || !beginAction('reset')) return
    try { const j = await post(`/simulations/${sid}/reset`); setState(j); prevM.current = null; setDeltas({}); endAction('reset', true); pushToast('success', 'Simulation reset — back to tick 0') }
    catch { endAction('reset', false); pushToast('error', 'Reset failed — backend not reachable.') }
  }
  const doDecision = async (kind: 'approve' | 'reject') => {
    if (!sid || !beginAction(kind)) return
    try {
      const j = await post(`/simulations/${sid}/${kind}`); setState(j); endAction(kind, true)
      pushToast('success', kind === 'approve' ? 'Decision approved — severity-first allocation. Resuming; LLM coordination runs next tick.' : 'Fair distribution chosen — resuming; LLM coordination runs next tick.')
    } catch { endAction(kind, false); pushToast('error', 'Decision failed to send — backend not reachable.') }
  }
  const doCompare = async () => {
    if (!beginAction('compare')) return
    try { const j = await post('/compare', { ticks: 15, population: pop, flood_intensity: flood }); setCompare(j); endAction('compare', true); pushToast('success', 'Comparison complete — ReliefNet vs Baseline over 15 ticks') }
    catch { endAction('compare', false); pushToast('error', 'Comparison failed — backend not reachable (it runs many ticks, give it time and retry).') }
  }
  const changeMode = (md: string) => { if (md === mode) return; setMode(md); pushToast('info', `Mode set to ${md === 'reliefnet' ? 'ReliefNet (LLM Coordinator)' : 'Baseline (FIFO rules)'} — applies to the next New Simulation`) }
  const changeSpeed = (s: number) => { setSpeed(s); pushToast('info', `Playback speed ${s}x`) }

  // ---- Live updates ----
  useEffect(() => { if (!sid) return; const ws = new WebSocket(`${WS_API}/ws/${sid}`); ws.onmessage = e => { try { setState(JSON.parse(e.data)) } catch { /* ignore */ } }; return () => ws.close() }, [sid])
  useEffect(() => {
    if (running && sid) {
      timer.current = setInterval(async () => {
        if (inFlight.current) return; inFlight.current = true; setPlayBusy(true)
        try {
          const j = await post(`/simulations/${sid}/steps`, { ticks: 3 }); setState(j)
          if (j.pending_decision) setRunning(false)
          else if (j.metrics?.waiting === 0) { setRunning(false); pushToast('success', `Simulation finished — all ${j.metrics.rescued} people rescued by tick ${j.tick}`) }
        } catch { /* transient errors are ignored while playing; status bar keeps showing Running */ }
        finally { inFlight.current = false; setPlayBusy(false) }
      }, 1500 / speed)
    } else clearInterval(timer.current)
    return () => clearInterval(timer.current)
  }, [running, sid, speed])

  // Pending-decision toast (once per decision) + feed auto-scroll + KPI deltas
  useEffect(() => {
    const pd = state?.pending_decision
    if (pd && pendingToastRef.current !== pd.id) { pendingToastRef.current = pd.id; setRunning(false); pushToast('info', 'Simulation paused — a human decision is needed below') }
    if (!pd) pendingToastRef.current = null
  }, [state?.pending_decision])
  useEffect(() => { if (feedRef.current) feedRef.current.scrollTop = 0 }, [state?.log?.length])
  useEffect(() => {
    const mm = state?.metrics; if (!mm) return
    const p = prevM.current
    if (p && p.tick !== mm.tick) setDeltas({ rescued: mm.rescued - p.rescued, waiting: mm.waiting - p.waiting, critical_waiting: mm.critical_waiting - p.critical_waiting, fairness_jain: +(mm.fairness_jain - p.fairness_jain).toFixed(3) })
    prevM.current = mm
  }, [state?.metrics])

  // ---- Derived view data ----
  const m = state?.metrics; const hist = state?.history || []; const coord = state?.coordination
  const nextCoord = coord?.next_coordination_tick
  const totalPop = (state?.zones || []).reduce((a: number, z: any) => a + z.population, 0) || pop
  const anyBusy = busy !== null
  const inCoordRange = !!state && nextCoord != null && state.tick + 1 >= nextCoord && state.mode === 'reliefnet'

  let phase: { dot: string; text: string; pulse: boolean; bar: string }
  if (state?.pending_decision) phase = { dot: 'bg-red-500', pulse: true, bar: 'bg-red-50 border-red-300 text-red-900', text: 'PAUSED — waiting for YOUR decision below' }
  else if (busy === 'step' || busy === 'batch' || (running && playBusy)) phase = inCoordRange
    ? { dot: 'bg-purple-500', pulse: true, bar: 'bg-purple-50 border-purple-300 text-purple-900', text: 'LLM coordination running — coordinator, rescue, supply & hospital agents are thinking…' }
    : { dot: 'bg-blue-500', pulse: true, bar: 'bg-blue-50 border-blue-300 text-blue-900', text: `Stepping — fast tick ${(state?.tick ?? 0) + 1} executing (rules, no LLM wait)` }
  else if (running) phase = { dot: 'bg-green-500', pulse: true, bar: 'bg-green-50 border-green-300 text-green-900', text: `Running — fast tick ${state?.tick} (rules executing, LLM coordination at tick ${nextCoord})` }
  else if (!state) phase = { dot: 'bg-slate-400', pulse: false, bar: 'bg-slate-50 border-slate-300 text-slate-700', text: 'Connecting to backend…' }
  else if (m && m.waiting === 0 && state.tick > 0) phase = { dot: 'bg-emerald-500', pulse: false, bar: 'bg-emerald-50 border-emerald-300 text-emerald-900', text: `Finished — all ${m.rescued} people rescued at tick ${state.tick}` }
  else if (state.tick > 0 || state.status === 'paused') phase = { dot: 'bg-amber-500', pulse: false, bar: 'bg-amber-50 border-amber-300 text-amber-900', text: `Paused — at tick ${state.tick}. Press Start to continue` }
  else phase = { dot: 'bg-slate-400', pulse: false, bar: 'bg-slate-50 border-slate-300 text-slate-700', text: 'Idle — configure the scenario, then press Start' }

  const kpis: any[] = [
    { k: 'Tick', v: state?.tick ?? 0, d: null, goodUp: true },
    { k: 'Rescued', v: m?.rescued ?? 0, d: deltas.rescued, goodUp: true },
    { k: 'Waiting', v: m?.waiting ?? 0, d: deltas.waiting, goodUp: false },
    { k: 'Critical waiting', v: m?.critical_waiting ?? 0, d: deltas.critical_waiting, goodUp: false },
    { k: 'Fairness (Jain)', v: m?.fairness_jain ?? '-', d: deltas.fairness_jain, goodUp: true },
  ]
  const verdict = compare ? (() => {
    const b = compare.baseline.final, r = compare.reliefnet.final
    const parts: string[] = []
    if (r.rescued === b.rescued) parts.push(`Both rescued the same total of people (${r.rescued}) — the teams can only carry so many people per tick, so the total is the same`)
    else if (r.rescued > b.rescued) parts.push(`ReliefNet rescued ${r.rescued - b.rescued} more people in total (${r.rescued} vs ${b.rescued})`)
    else parts.push(`Baseline rescued ${b.rescued - r.rescued} more people in total (${b.rescued} vs ${r.rescued})`)
    const dc = (r.critical_rescued ?? 0) - (b.critical_rescued ?? 0)
    if (dc > 0) parts.push(`BUT ReliefNet saved ${r.critical_rescued} very sick people vs Baseline's ${b.critical_rescued}`)
    else if (dc < 0) parts.push(`Baseline saved ${b.critical_rescued} very sick people vs ReliefNet's ${r.critical_rescued}`)
    const dw = +(((b.avg_critical_response_time ?? 0) - (r.avg_critical_response_time ?? 0))).toFixed(2)
    if (dw > 0) parts.push(`very sick people waited ${dw} ticks less on average with ReliefNet`)
    else if (dw < 0) parts.push(`very sick people waited ${-dw} ticks less on average with Baseline`)
    const good = (r.critical_rescued ?? 0) >= (b.critical_rescued ?? 0) && (r.avg_critical_response_time ?? 0) <= (b.avg_critical_response_time ?? 0)
    return { text: `Verdict: ${parts.join(' • ')} (after 15 ticks)`, good }
  })() : null
  const cmpRows = compare ? (() => {
    const b = compare.baseline.final, r = compare.reliefnet.final
    const rows = [
      { label: 'People rescued (total)', b: b.rescued, r: r.rescued, higher: true },
      { label: 'Very sick people rescued', b: b.critical_rescued ?? 0, r: r.critical_rescued ?? 0, higher: true },
      { label: 'How long very sick people waited (ticks)', b: b.avg_critical_response_time ?? 0, r: r.avg_critical_response_time ?? 0, higher: false },
      { label: 'Very sick people still waiting', b: b.critical_waiting, r: r.critical_waiting, higher: false },
      { label: 'Fairness — very sick people rescued evenly across zones (0–1, higher = fairer)', b: b.critical_fairness_jain ?? '-', r: r.critical_fairness_jain ?? '-', higher: true },
      { label: 'Fairness — all rescues shared across zones (0–1, higher = fairer)', b: b.fairness_jain, r: r.fairness_jain, higher: true },
    ]
    return rows.map(row => ({ ...row, win: row.b === row.r ? '' : (row.higher ? (row.r > row.b ? 'r' : 'b') : (row.r < row.b ? 'r' : 'b')) }))
  })() : []

  const waitingVictims = (state?.victims || []).filter((v: any) => v.status === 'waiting')
  const criticalVictims = waitingVictims.filter((v: any) => v.severity >= 4).slice(0, 80)
  const normalVictims = waitingVictims.filter((v: any) => v.severity < 4).slice(0, 200)
  const rescuedVictims = (state?.victims || []).filter((v: any) => v.status !== 'waiting').slice(0, 120)

  return <div className="min-h-screen bg-slate-100 flex">
    {/* Toasts */}
    <div className="fixed top-4 right-4 space-y-2 w-[340px] max-w-[90vw]" style={{ zIndex: 2000 }}>
      {toasts.map(t => <div key={t.id} className={`toast-in rounded-lg px-4 py-3 shadow-lg text-sm text-white ${t.kind === 'success' ? 'bg-emerald-600' : t.kind === 'error' ? 'bg-red-600' : 'bg-slate-800'}`}>{t.kind === 'success' ? '✓ ' : t.kind === 'error' ? '✕ ' : 'ℹ '}{t.text}</div>)}
    </div>

    <aside className="w-72 bg-slate-900 text-white p-5 space-y-4 shrink-0 overflow-y-auto">
      <div>
        <h1 className="text-2xl font-bold">🌊 ReliefNet</h1>
        <p className="text-sm text-slate-300 mt-1">Multi-Agent Disaster Management — Karachi flood simulation</p>
      </div>
      <div className="rounded-lg bg-slate-800 p-3 text-xs space-y-1">
        <div className="flex items-center gap-2">
          <span className={`h-2.5 w-2.5 rounded-full ${health === null ? 'bg-slate-400' : health.online ? 'bg-green-400' : 'bg-amber-400 animate-pulse'}`} />
          <span className="font-semibold">{health === null ? 'Checking backend…' : health.online ? 'Backend online' : 'Backend offline / waking up'}</span>
        </div>
        {health?.online && <div className="text-slate-300">LLM: {health.llm?.provider} • {health.llm?.model}{health.llm?.free ? ' (free)' : ''}<br />LangGraph: {health.langgraph ? 'active' : 'unavailable'}</div>}
        {!health?.online && health !== null && <div className="text-slate-400">Free servers sleep when idle — first request can take ~50s.</div>}
      </div>
      <label className="block text-sm">Population <span className="text-slate-400">({pop})</span>
        <input type="number" value={pop} disabled={busy === 'create'} onChange={e => setPop(+e.target.value)} className="w-full text-black rounded-lg p-2 mt-1 disabled:opacity-50" /></label>
      <label className="block text-sm">Flood intensity <span className="text-slate-400">({flood})</span>
        <input type="range" min="0.1" max="1" step="0.05" value={flood} onChange={e => setFlood(+e.target.value)} className="w-full accent-blue-500" /></label>
      <div className="text-sm">Playback speed
        <div className="grid grid-cols-4 gap-1 mt-1">
          {[0.5, 1, 2, 3].map(s => <button key={s} onClick={() => changeSpeed(s)} className={`rounded-lg py-1.5 text-sm transition-all duration-150 active:scale-95 ${speed === s ? 'bg-blue-600 text-white font-bold shadow' : 'bg-slate-700 text-slate-200 hover:bg-slate-600'}`}>{s}x</button>)}
        </div></div>
      <div className="text-sm">Mode
        <div className="grid grid-cols-2 gap-1 mt-1">
          <button onClick={() => changeMode('reliefnet')} className={`rounded-lg py-2 text-xs px-1 transition-all duration-150 active:scale-95 ${mode === 'reliefnet' ? 'bg-purple-600 text-white font-bold shadow' : 'bg-slate-700 text-slate-200 hover:bg-slate-600'}`}>ReliefNet<br /><span className="font-normal opacity-80">LLM Coordinator</span></button>
          <button onClick={() => changeMode('baseline')} className={`rounded-lg py-2 text-xs px-1 transition-all duration-150 active:scale-95 ${mode === 'baseline' ? 'bg-purple-600 text-white font-bold shadow' : 'bg-slate-700 text-slate-200 hover:bg-slate-600'}`}>Baseline<br /><span className="font-normal opacity-80">FIFO rules only</span></button>
        </div></div>
      <ActionButton busy={busy === 'create'} flash={flash['create']} label="＋ New Simulation" workingLabel="Creating…" successLabel="Created" className="w-full bg-blue-600 text-white" onClick={createSim} />
      <div className="grid grid-cols-2 gap-2">
        <ActionButton busy={busy === 'start'} flash={flash['start']} label={running ? '▶ Running…' : '▶ Start'} workingLabel="Starting…" successLabel="Running" className="bg-green-600 text-white" onClick={doStart} disabled={running || !!state?.pending_decision} />
        <ActionButton busy={busy === 'pause'} flash={flash['pause']} label="⏸ Pause" workingLabel="Pausing…" successLabel="Paused" className="bg-amber-600 text-white" onClick={doPause} disabled={!running && state?.status !== 'running'} />
        <ActionButton busy={busy === 'step'} flash={flash['step']} label="Step +1" workingLabel="Stepping…" successLabel="Stepped" className="bg-slate-600 text-white" onClick={doStep} disabled={running || !!state?.pending_decision} />
        <ActionButton busy={busy === 'batch'} flash={flash['batch']} label="Step ×3" workingLabel="Stepping ×3…" successLabel="Stepped ×3" className="bg-slate-600 text-white" onClick={doBatch} disabled={running || !!state?.pending_decision} />
      </div>
      <ActionButton busy={busy === 'reset'} flash={flash['reset']} label="↺ Reset Simulation" workingLabel="Resetting…" successLabel="Reset done" className="w-full bg-red-600 text-white" onClick={doReset} />
      <ActionButton busy={busy === 'compare'} flash={flash['compare']} label="⚖ Run Comparison (Baseline vs ReliefNet)" workingLabel="Comparing… (runs 30 sims ticks)" successLabel="Comparison done" className="w-full bg-purple-600 text-white" onClick={doCompare} />
      <p className="text-xs text-slate-400">Runs 100% offline with a rule-based mock LLM if no free Gemini/OpenRouter key is set. LLM coordination runs every 5 ticks; other ticks are fast rule ticks.</p>
    </aside>

    <main className="flex-1 p-5 space-y-4 overflow-auto min-w-0">
      {/* Status bar */}
      <div className={`rounded-xl border px-4 py-3 shadow-sm ${phase.bar}`}>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span className="flex items-center gap-2 font-semibold"><span className={`h-3 w-3 rounded-full ${phase.dot} ${phase.pulse ? 'animate-pulse' : ''}`} />{phase.text}</span>
          {anyBusy && <span className="flex items-center gap-2 text-xs opacity-80"><span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-current/30 border-t-current" />working…</span>}
          <span className="ml-auto flex flex-wrap gap-2 text-xs">
            <span className="rounded-full bg-white/70 px-2 py-0.5">Mode: <b>{state?.mode || mode}</b></span>
            <span className="rounded-full bg-white/70 px-2 py-0.5">Last LLM coordination: <b>tick {coord?.last_coordination_tick ?? 0}</b></span>
            <span className="rounded-full bg-white/70 px-2 py-0.5">Next: <b>tick {nextCoord ?? '-'}</b></span>
            <span className="rounded-full bg-white/70 px-2 py-0.5">Sim ID: <b>{sid || '—'}</b></span>
          </span>
        </div>
        <div className="mt-2 grid grid-cols-2 gap-3 text-xs">
          <div>Tick progress <div className="h-2 rounded-full bg-black/10 mt-0.5 overflow-hidden"><div className="h-full bg-blue-600 transition-all duration-500" style={{ width: `${Math.min(100, ((state?.tick ?? 0) / TARGET_TICKS) * 100)}%` }} /></div><span className="opacity-70">tick {state?.tick ?? 0} / {TARGET_TICKS}</span></div>
          <div>Rescue progress <div className="h-2 rounded-full bg-black/10 mt-0.5 overflow-hidden"><div className="h-full bg-emerald-500 transition-all duration-500" style={{ width: `${totalPop ? Math.min(100, ((m?.rescued ?? 0) / totalPop) * 100) : 0}%` }} /></div><span className="opacity-70">{m?.rescued ?? 0} / {totalPop} people rescued</span></div>
        </div>
      </div>

      {state?.pending_decision && <div className="rounded-xl border-2 border-amber-400 bg-amber-50 p-4 shadow decision-pulse">
        <div className="text-lg font-bold text-amber-900">⚠ Human decision needed — simulation is paused</div>
        <p className="text-amber-900 mt-1">{state.pending_decision.message}</p>
        <div className="mt-3 flex gap-2">
          <ActionButton busy={busy === 'approve'} flash={flash['approve']} label="✓ Approve — severity first" workingLabel="Approving…" successLabel="Approved" className="bg-green-600 text-white" onClick={() => doDecision('approve')} />
          <ActionButton busy={busy === 'reject'} flash={flash['reject']} label="✕ Reject — distribute fairly" workingLabel="Rejecting…" successLabel="Rejected" className="bg-red-600 text-white" onClick={() => doDecision('reject')} />
        </div>
      </div>}

      {/* KPI cards */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        {kpis.map((it: any) => <div key={it.k} className="bg-white rounded-xl shadow p-4">
          <div className="text-xs text-slate-500">{it.k}</div>
          <div className="flex items-baseline gap-2">
            <span key={String(it.v)} className="kpi-pop inline-block text-2xl font-bold">{it.v}</span>
            {it.d !== null && it.d !== undefined && it.d !== 0 && <span className={`text-xs font-semibold ${((it.d > 0) === it.goodUp) ? 'text-emerald-600' : 'text-red-500'}`}>{it.d > 0 ? '▲' : '▼'} {Math.abs(it.d)}</span>}
          </div>
        </div>)}
      </div>

      {/* Supplies / hospitals strip */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
        {[['🍞 Food remaining', m?.resources?.food], ['💧 Water remaining', m?.resources?.water], ['💊 Medicine remaining', m?.resources?.medicine]].map(([k, v]: any) => <div key={k} className="bg-white rounded-xl shadow p-3"><div className="text-xs text-slate-500">{k}</div><div className="text-xl font-bold">{v ?? '-'}</div></div>)}
        <div className="bg-white rounded-xl shadow p-3"><div className="text-xs text-slate-500">Hospital occupancy</div><div className="text-xl font-bold">{m ? `${Math.round(m.hospital_occupancy * 100)}%` : '-'}</div><div className="h-2 rounded-full bg-slate-100 mt-1 overflow-hidden"><div className="h-full bg-rose-400 transition-all duration-500" style={{ width: `${(m?.hospital_occupancy ?? 0) * 100}%` }} /></div></div>
      </div>

      {/* Map */}
      <div className="bg-white rounded-xl shadow p-2 relative" style={{ height: 400 }}>
        <MapContainer center={[24.87, 67.03]} zoom={11} style={{ height: '100%' }}>
          <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution="© OpenStreetMap" />
          {state?.zones?.map((z: any, i: number) => <Circle key={`z${i}`} center={ZONE_CENTERS[i]} radius={700 + z.flood_level * 2600} color="#1e40af" weight={1.5} fillColor="#2563eb" fillOpacity={0.12 + z.flood_level * 0.5}><Popup><b>{z.zone}</b><br />Flood level: {(z.flood_level * 100).toFixed(0)}%<br />Waiting: {z.waiting} (critical: {z.critical})<br />Rescued: {z.rescued}/{z.population} ({Math.round(z.rescued_ratio * 100)}%)</Popup></Circle>)}
          {rescuedVictims.map((v: any) => <CircleMarker key={`r${v.id}`} center={[v.lat, v.lng]} radius={2.5} color="#16a34a" fillColor="#22c55e" fillOpacity={0.6} weight={0.5}><Popup>Victim {v.id} — {v.status}, severity {v.severity}</Popup></CircleMarker>)}
          {normalVictims.map((v: any) => <CircleMarker key={`w${v.id}`} center={[v.lat, v.lng]} radius={3.5} color="#d97706" fillColor="#f59e0b" fillOpacity={0.85} weight={1}><Popup>Victim {v.id} — waiting, severity {v.severity}</Popup></CircleMarker>)}
          {criticalVictims.map((v: any) => <Marker key={`c${v.id}`} position={[v.lat, v.lng]} icon={criticalIcon}><Popup>Victim {v.id} — <b>CRITICAL</b>, severity {v.severity}, waiting</Popup></Marker>)}
          {state?.hospitals?.map((h: any, i: number) => <Marker key={`h${i}`} position={[h.lat, h.lng]} icon={hospitalIcon}><Popup><b>{h.name}</b> (hospital)<br />Beds: {h.occupied}/{h.capacity} occupied — {h.capacity - h.occupied} free</Popup></Marker>)}
          {state?.depots?.map((d: any, i: number) => <Marker key={`d${i}`} position={[d.lat, d.lng]} icon={depotIcon}><Popup><b>{d.name}</b> (supply depot)<br />Food: {d.food} • Water: {d.water} • Medicine: {d.medicine}</Popup></Marker>)}
        </MapContainer>
        <div className="absolute bottom-4 left-4 bg-white/95 rounded-lg shadow px-3 py-2 text-xs space-y-1" style={{ zIndex: 500 }}>
          <div className="font-bold">Legend</div>
          <div><span className="inline-block h-3 w-3 rounded-full bg-blue-600/50 border border-blue-800 mr-1 align-middle" /> Flood zone (darker/bigger = worse)</div>
          <div><span className="inline-block h-3 w-3 rounded-full bg-red-600 mr-1 align-middle animate-pulse" /> Critical victim (severity ≥ 4)</div>
          <div><span className="inline-block h-3 w-3 rounded-full bg-amber-500 mr-1 align-middle" /> Waiting victim</div>
          <div><span className="inline-block h-3 w-3 rounded-full bg-green-500 mr-1 align-middle" /> Rescued / hospitalised</div>
          <div><span className="inline-block rounded bg-emerald-600 text-white text-center w-4 mr-1 align-middle">✚</span> Hospital <span className="inline-block rounded bg-purple-600 text-white text-center w-4 ml-2 mr-1 align-middle">▣</span> Depot</div>
        </div>
      </div>

      <div className="grid md:grid-cols-2 gap-4">
        <div className="bg-white rounded-xl shadow p-4"><h3 className="font-bold mb-2">Rescued & Fairness over time</h3><ResponsiveContainer width="100%" height={230}><LineChart data={hist}><XAxis dataKey="tick" /><YAxis /><Tooltip /><Legend /><Line type="monotone" dataKey="rescued" stroke="#16a34a" strokeWidth={2} dot={false} isAnimationActive={false} /><Line type="monotone" dataKey="fairness_jain" stroke="#2563eb" strokeWidth={2} dot={false} isAnimationActive={false} /></LineChart></ResponsiveContainer></div>
        <div className="bg-white rounded-xl shadow p-4">
          <h3 className="font-bold mb-2">Agent activity (live) <span className="text-xs font-normal text-slate-500">— newest first • purple LLM = agents really talked to the AI • grey RULES = quick step using the last plan</span></h3>
          <div ref={feedRef} className="h-[230px] overflow-auto text-sm space-y-2 pr-1">
            {[...(state?.log || [])].reverse().map((l: any, i: number) => {
              const isFast = String(l.message).includes('fast rule path')
              const isFallback = l.agent === 'llm' || /fell back|timeout|fallback/i.test(String(l.message))
              const isLLM = !isFast && !isFallback && ['coordinator', 'rescue', 'supply', 'hospital'].includes(l.agent)
              const isMonitor = l.agent === 'monitor' && !isFast && !isFallback
              return <div key={`${l.tick}-${i}`} className={`rounded-lg px-3 py-2 ${isFallback ? 'bg-amber-50 border border-amber-200' : isLLM ? 'bg-purple-50 border border-purple-200' : isFast ? 'opacity-55' : isMonitor ? 'bg-indigo-50/70 border border-indigo-100 border-l-4 border-l-indigo-400' : 'bg-slate-50'}`}>
                <span className="text-slate-400 text-xs mr-1.5">tick {l.tick}</span>
                <span className={`inline-block rounded px-1.5 py-0.5 text-[11px] font-bold mr-1.5 ${AGENT_BADGE[l.agent] || 'bg-slate-200 text-slate-700'}`}>{AGENT_LABEL[l.agent] || l.agent}</span>
                {isLLM && <span className="inline-block rounded bg-purple-600 text-white px-1.5 py-0.5 text-[10px] font-bold mr-1.5">LLM</span>}
                {isFast && <span className="inline-block rounded bg-slate-300 text-slate-700 px-1.5 py-0.5 text-[10px] font-bold mr-1.5">RULES</span>}
                {isFallback && <span className="inline-block rounded bg-amber-500 text-white px-1.5 py-0.5 text-[10px] font-bold mr-1.5">FALLBACK</span>}
                <span className="leading-relaxed">{l.message}</span>
              </div>
            })}
            {(!state?.log || state.log.length === 0) && <div className="text-slate-400">No agent activity yet — create a simulation and press Start.</div>}
          </div>
        </div>
      </div>

      {compare && <div className="bg-white rounded-xl shadow p-4"><h3 className="font-bold mb-2">Comparison — final metrics after 15 ticks</h3>
        {verdict && <div className={`rounded-lg px-3 py-2 mb-3 font-semibold ${verdict.good ? 'bg-emerald-50 text-emerald-800 border border-emerald-200' : 'bg-amber-50 text-amber-800 border border-amber-200'}`}>🏆 {verdict.text}</div>}
        <ResponsiveContainer width="100%" height={220}><BarChart data={[{ name: 'Baseline', rescued: compare.baseline.final.rescued, fairness: compare.baseline.final.fairness_jain }, { name: 'ReliefNet', rescued: compare.reliefnet.final.rescued, fairness: compare.reliefnet.final.fairness_jain }]}><XAxis dataKey="name" /><YAxis /><Tooltip /><Legend /><Bar dataKey="rescued" fill="#16a34a" /></BarChart></ResponsiveContainer>
        <table className="w-full text-sm mt-2"><thead><tr className="border-b"><th className="text-left py-1">What we count</th><th>Baseline (first come, first served)</th><th>ReliefNet (sickest first)</th></tr></thead><tbody>{cmpRows.map(row => <tr key={row.label} className="border-b last:border-0"><td className="py-1 font-medium">{row.label}</td><td className={`text-center ${row.win === 'b' ? 'font-bold text-emerald-700 bg-emerald-50' : ''}`}>{row.b}</td><td className={`text-center ${row.win === 'r' ? 'font-bold text-emerald-700 bg-emerald-50' : ''}`}>{row.r}</td></tr>)}</tbody></table>
        <p className="text-sm text-slate-600 mt-2"><strong>What this means:</strong> both sides have the same rescue teams, so the total number rescued can be the same — the real difference is WHO gets saved first. ReliefNet saves the sickest people first and shares them fairly across all zones. Baseline takes people in the order they asked for help, so very sick people wait much longer and some are still waiting at the end.</p></div>}
    </main>

    {/* ReliefNet Assistant — context-aware chatbot (live simulation state) */}
    <ChatPanel api={API} sid={sid} tick={state?.tick ?? null} simActive={!!state} health={health} />
  </div>
}
