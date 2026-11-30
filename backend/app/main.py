
import asyncio, copy, uuid
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from .simulation import Simulation
from .llm_factory import llm_info
from .agents_graph import run_coordination, run_fast_coordination, build_hitl_graph, HAS_LG
from .chat import chat_reply
from . import db
app=FastAPI(title="ReliefNet API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
SIMS={}
class CreateReq(BaseModel):
    population:int=120; flood_intensity:float=0.35; resources_scale:float=1.0; mode:str="reliefnet"; seed:int=42
class CompareReq(BaseModel):
    ticks:int=15; population:int=120; flood_intensity:float=0.35; seed:int=42
class StepsReq(BaseModel):
    ticks:int=5
class ChatReq(BaseModel):
    message:str; simulation_id:str|None=None; history:list=[]
@app.get("/health")
def health(): return {"status":"ok","llm":llm_info(),"langgraph":HAS_LG}
@app.post("/simulations")
def create(req:CreateReq):
    sid=str(uuid.uuid4())[:8]; sim=Simulation(**req.model_dump()); SIMS[sid]=sim
    try:
        s=db.Session(); s.add(db.SimRecord(name=sid,mode=req.mode,config=req.model_dump_json())); s.commit(); s.close()
    except Exception: pass
    return {"id":sid, **sim.state()}
@app.get("/simulations")
def list_sims(): return [{"id":k,"mode":v.mode,"status":v.status,"tick":v.tick} for k,v in SIMS.items()]
def get_sim(sid):
    if sid not in SIMS: SIMS[sid]=Simulation()
    return SIMS[sid]
@app.post("/simulations/{sid}/start")
def start(sid:str): s=get_sim(sid); s.status="running"; return s.state()
@app.post("/simulations/{sid}/pause")
def pause(sid:str): s=get_sim(sid); s.status="paused"; return s.state()
def _coordinate(s):
    """Hybrid coordination: full LangGraph LLM coordination ONLY on coordination
    ticks (every 5th tick, fairness drop below 0.85, or after a HITL conflict);
    every other tick takes the fast rule path with NO LLM network calls and
    reuses the persisted strategy. Results are recorded in the sim's log/state."""
    if s.mode!="reliefnet" or s.pending_decision: return
    due,reason=s.coordination_due()
    try:
        if due: result=run_coordination(s.tick, s.metrics())
        else: result=run_fast_coordination(s.tick, s.metrics(), s.last_strategy, s.next_coordination_tick())
        s.apply_coordination(result, llm=due, reason=reason)
    except Exception: pass
def _step_and_coordinate(s):
    s.step(); _coordinate(s)
    return s.state()
@app.post("/simulations/{sid}/step")
def step(sid:str):
    return _step_and_coordinate(get_sim(sid))
@app.post("/simulations/{sid}/steps")
def steps(sid:str, req:StepsReq):
    """Batch step: advance up to N ticks (capped at 20) in ONE request and return
    the final state. Stops early if a tick pauses for a human (HITL) decision."""
    s=get_sim(sid); n=max(1,min(req.ticks,20)); st=s.state()
    for _ in range(n):
        if s.pending_decision: break
        st=_step_and_coordinate(s)
        if s.pending_decision: break
    return st
@app.post("/simulations/{sid}/reset")
def reset(sid:str): s=get_sim(sid); s.reset(); return s.state()
@app.get("/simulations/{sid}/state")
def state(sid:str): return get_sim(sid).state()
@app.get("/simulations/{sid}/metrics")
def metrics(sid:str): s=get_sim(sid); return {"current":s.metrics(),"history":s.history}
@app.get("/simulations/{sid}/log")
def log(sid:str): return get_sim(sid).log
@app.post("/simulations/{sid}/approve")
def approve(sid:str): return get_sim(sid).approve(True)
@app.post("/simulations/{sid}/reject")
def reject(sid:str): return get_sim(sid).approve(False)
@app.post("/chat")
def chat(req:ChatReq):
    """ReliefNet Assistant: context-aware chatbot. Static project knowledge +
    the LIVE state of the requested simulation (or the most recent one) are
    injected into the prompt; free LLM providers only (see app/chat.py)."""
    sim=None; sid=None
    if req.simulation_id:
        if req.simulation_id in SIMS: sim=SIMS[req.simulation_id]; sid=req.simulation_id
    elif SIMS:
        sid,sim=next(reversed(list(SIMS.items())))
    reply,snap=chat_reply(req.message, sim=sim, history=req.history)
    return {"reply":reply,"provider":llm_info(),"simulation_id":sid,"live":snap is not None,
            "tick":snap["tick"] if snap else None}
@app.post("/compare")
def compare(req:CompareReq):
    out={}
    for mode in ("baseline","reliefnet"):
        sim=Simulation(population=req.population, flood_intensity=req.flood_intensity, mode=mode, seed=req.seed)
        sim._hitl_done=True  # auto-resolve HITL for batch comparison
        for _ in range(req.ticks):
            if sim.pending_decision: sim.approve(True)
            sim.step()
        out[mode]={"final":sim.metrics(),"history":sim.history}
    return out
@app.post("/hitl-demo")
def hitl_demo():
    """Separate demo endpoint: creates a LangGraph interrupt graph and reports it pauses awaiting resume (see scripts/hitl_demo.py to resume interactively). Live API approval is the /approve endpoint above."""
    return {"mechanism":"langgraph_interrupt_demo_plus_api_approval","live_approval":"POST /simulations/{id}/approve|reject","langgraph_available":HAS_LG,"note":"Run backend/scripts/hitl_demo.py for a full interrupt/resume cycle with SqliteSaver checkpointer."}
@app.websocket("/ws/{sid}")
async def ws(ws_:WebSocket, sid:str):
    await ws_.accept(); s=get_sim(sid)
    try:
        while True:
            await ws_.send_json(s.state()); await asyncio.sleep(1)
    except WebSocketDisconnect: pass
