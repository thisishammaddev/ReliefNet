import { useEffect, useRef, useState } from 'react'
import { MapContainer, TileLayer, CircleMarker, Circle, Popup } from 'react-leaflet'
import { LineChart, Line, XAxis, YAxis, Tooltip, Legend, ResponsiveContainer, BarChart, Bar } from 'recharts'
const API=(import.meta.env.VITE_API_URL||'http://localhost:8000').replace(/\/$/,'')
const WS_API=API.replace(/^http/,'ws')
export default function App(){
 const [sid,setSid]=useState(''); const [state,setState]=useState<any>(null); const [running,setRunning]=useState(false)
 const [pop,setPop]=useState(120); const [flood,setFlood]=useState(0.35); const [mode,setMode]=useState('reliefnet'); const [speed,setSpeed]=useState(1)
 const [compare,setCompare]=useState<any>(null); const timer=useRef<any>(null); const inFlight=useRef(false)
 const create=async()=>{ const r=await fetch(`${API}/simulations`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({population:pop,flood_intensity:flood,mode})}); const j=await r.json(); setSid(j.id); setState(j)}
 useEffect(()=>{create()},[])
 useEffect(()=>{ if(!sid) return; const ws=new WebSocket(`${WS_API}/ws/${sid}`); ws.onmessage=e=>{try{setState(JSON.parse(e.data))}catch{}}; return ()=>ws.close()},[sid])
 useEffect(()=>{ if(running&&sid){ timer.current=setInterval(async()=>{ if(inFlight.current) return; inFlight.current=true; try{ const r=await fetch(`${API}/simulations/${sid}/steps`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ticks:3})}); const j=await r.json(); setState(j); if(j.pending_decision) setRunning(false) }catch{} finally{ inFlight.current=false } },1500/speed)} else clearInterval(timer.current); return ()=>clearInterval(timer.current)},[running,sid,speed])
 const act=async(a:string)=>{ if(!sid)return; const r=await fetch(`${API}/simulations/${sid}/${a}`,{method:'POST'}); setState(await r.json())}
 const doCompare=async()=>{ const r=await fetch(`${API}/compare`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ticks:15,population:pop,flood_intensity:flood})}); setCompare(await r.json())}
 const m=state?.metrics; const hist=state?.history||[]
 return <div className="min-h-screen bg-slate-100 flex">
  <aside className="w-72 bg-slate-900 text-white p-5 space-y-4 shrink-0">
   <h1 className="text-2xl font-bold">🌊 ReliefNet</h1><p className="text-sm text-slate-300">Multi-Agent Disaster Management — Karachi flood simulation</p>
   <label className="block text-sm">Population <input type="number" value={pop} onChange={e=>setPop(+e.target.value)} className="w-full text-black rounded p-2 mt-1"/></label>
   <label className="block text-sm">Flood intensity ({flood}) <input type="range" min="0.1" max="1" step="0.05" value={flood} onChange={e=>setFlood(+e.target.value)} className="w-full"/></label>
   <label className="block text-sm">Speed ({speed}x) <input type="range" min="0.5" max="3" step="0.5" value={speed} onChange={e=>setSpeed(+e.target.value)} className="w-full"/></label>
   <label className="block text-sm">Mode <select value={mode} onChange={e=>setMode(e.target.value)} className="w-full text-black rounded p-2 mt-1"><option value="reliefnet">ReliefNet (LLM Coordinator)</option><option value="baseline">Baseline (FIFO rules)</option></select></label>
   <button onClick={create} className="w-full bg-blue-600 rounded p-2">New Simulation</button>
   <div className="grid grid-cols-2 gap-2">
    <button onClick={()=>setRunning(true)} className="bg-green-600 rounded p-2">▶ Start</button>
    <button onClick={()=>{setRunning(false);act('pause')}} className="bg-amber-600 rounded p-2">⏸ Pause</button>
    <button onClick={()=>act('step')} className="bg-slate-600 rounded p-2">Step</button>
    <button onClick={()=>{setRunning(false);act('reset')}} className="bg-red-600 rounded p-2">Reset</button>
   </div>
   <button onClick={doCompare} className="w-full bg-purple-600 rounded p-2">Run Comparison (Baseline vs ReliefNet)</button>
   <p className="text-xs text-slate-400">Runs 100% offline with a rule-based mock LLM if no free Gemini/OpenRouter key is set.</p>
  </aside>
  <main className="flex-1 p-5 space-y-4 overflow-auto">
   {state?.pending_decision && <div className="bg-amber-100 border border-amber-400 p-4 rounded"><b>⚠ Human decision needed:</b> {state.pending_decision.message}<div className="mt-2 space-x-2"><button onClick={()=>act('approve')} className="bg-green-600 text-white px-3 py-1 rounded">Approve</button><button onClick={()=>act('reject')} className="bg-red-600 text-white px-3 py-1 rounded">Reject (fair)</button></div></div>}
   <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
    {[['Tick',state?.tick??0],['Rescued',m?.rescued??0],['Waiting',m?.waiting??0],['Critical waiting',m?.critical_waiting??0],['Fairness (Jain)',m?.fairness_jain??'-']].map(([k,v]:any)=><div key={k} className="bg-white rounded shadow p-4"><div className="text-xs text-slate-500">{k}</div><div className="text-2xl font-bold">{v}</div></div>)}
   </div>
   <div className="bg-white rounded shadow p-2" style={{height:380}}>
    <MapContainer center={[24.87,67.03]} zoom={11} style={{height:'100%'}}>
     <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution="© OpenStreetMap"/>
     {state?.zones?.map((z:any,i:number)=><Circle key={i} center={[ [24.8608,67.0011],[24.87,66.99],[24.84,67.13],[24.92,67.10],[24.99,67.06] ][i] as any} radius={800+z.flood_level*2500} color="blue" fillOpacity={z.flood_level*0.6}><Popup>{z.zone}: flood {z.flood_level}, waiting {z.waiting}</Popup></Circle>)}
     {state?.victims?.filter((v:any)=>v.status==='waiting').slice(0,200).map((v:any)=><CircleMarker key={v.id} center={[v.lat,v.lng]} radius={3} color={v.severity>=4?'red':'orange'}><Popup>Victim {v.id} severity {v.severity}</Popup></CircleMarker>)}
     {state?.hospitals?.map((h:any,i:number)=><CircleMarker key={'h'+i} center={[h.lat,h.lng]} radius={9} color="green"><Popup>{h.name}: {h.occupied}/{h.capacity}</Popup></CircleMarker>)}
     {state?.depots?.map((d:any,i:number)=><CircleMarker key={'d'+i} center={[d.lat,d.lng]} radius={8} color="purple"><Popup>{d.name}: food {d.food} water {d.water} med {d.medicine}</Popup></CircleMarker>)}
    </MapContainer>
   </div>
   <div className="grid md:grid-cols-2 gap-4">
    <div className="bg-white rounded shadow p-4"><h3 className="font-bold mb-2">Rescued & Fairness over time</h3><ResponsiveContainer width="100%" height={220}><LineChart data={hist}><XAxis dataKey="tick"/><YAxis/><Tooltip/><Legend/><Line type="monotone" dataKey="rescued" stroke="#16a34a"/><Line type="monotone" dataKey="fairness_jain" stroke="#2563eb"/></LineChart></ResponsiveContainer></div>
    <div className="bg-white rounded shadow p-4"><h3 className="font-bold mb-2">Agent activity (live)</h3><div className="h-[220px] overflow-auto text-sm space-y-1">{[...(state?.log||[])].reverse().map((l:any,i:number)=><div key={i}><span className="text-slate-400">t{l.tick}</span> <b>{l.agent}</b>: {l.message}</div>)}</div></div>
   </div>
   {compare && <div className="bg-white rounded shadow p-4"><h3 className="font-bold mb-2">Comparison — final metrics after 15 ticks</h3>
    <ResponsiveContainer width="100%" height={220}><BarChart data={[{name:'Baseline',rescued:compare.baseline.final.rescued,fairness:compare.baseline.final.fairness_jain},{name:'ReliefNet',rescued:compare.reliefnet.final.rescued,fairness:compare.reliefnet.final.fairness_jain}]}><XAxis dataKey="name"/><YAxis/><Tooltip/><Legend/><Bar dataKey="rescued" fill="#16a34a"/></BarChart></ResponsiveContainer>
    <table className="w-full text-sm mt-2"><thead><tr><th className="text-left">Mode</th><th>Rescued</th><th>Waiting</th><th>Avg response</th><th>Fairness</th></tr></thead><tbody>{['baseline','reliefnet'].map(k=><tr key={k}><td>{k}</td><td className="text-center">{compare[k].final.rescued}</td><td className="text-center">{compare[k].final.waiting}</td><td className="text-center">{compare[k].final.avg_response_time}</td><td className="text-center">{compare[k].final.fairness_jain}</td></tr>)}</tbody></table></div>}
  </main></div>
}
