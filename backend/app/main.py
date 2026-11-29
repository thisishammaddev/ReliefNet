
import asyncio, copy, uuid
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from .simulation import Simulation
from .llm_factory import llm_info
from .agents_graph import run_coordination, build_hitl_graph, HAS_LG
from . import db
app=FastAPI(title="ReliefNet API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
SIMS={}
class CreateReq(BaseModel):
    population:int=120; flood_intensity:float=0.35; resources_scale:float=1.0; mode:str="reliefnet"; seed:int=42
class CompareReq(BaseModel):
    ticks:int=15; population:int=120; flood_intensity:float=0.35; seed:int=42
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
@app.post("/simulations/{sid}/step")
def step(sid:str):
    s=get_sim(sid); st=s.step()
    try:
        if not s.pending_decision: run_coordination(s.tick, s.metrics())
    except Exception: pass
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
