
import random, math
from dataclasses import dataclass, field
from .metrics import jain_fairness, gini

def fairness_word(f: float) -> str:
    """Fairness score (0 to 1) in plain words anyone can understand."""
    if f >= 0.9: return "very fair"
    if f >= 0.75: return "fair"
    if f >= 0.6: return "a bit unfair"
    return "not fair — needs fixing"
ZONES=[
 {"name":"Saddar (Riverine)","lat":24.8608,"lng":67.0011,"river_distance":0.5},
 {"name":"Lyari","lat":24.87,"lng":66.99,"river_distance":1.0},
 {"name":"Korangi","lat":24.84,"lng":67.13,"river_distance":2.0},
 {"name":"Gulshan-e-Iqbal","lat":24.92,"lng":67.10,"river_distance":3.5},
 {"name":"North Karachi","lat":24.99,"lng":67.06,"river_distance":5.0},
]
@dataclass
class Victim:
    id:int; zone:int; lat:float; lng:float; severity:int; needs_water:bool=True; needs_food:bool=True; needs_medicine:bool=False
    status:str="waiting"; wait_ticks:int=0; assigned_tick:int=-1
@dataclass
class Simulation:
    population:int=120; flood_intensity:float=0.35; resources_scale:float=1.0; mode:str="reliefnet"; seed:int=42
    tick:int=0; status:str="idle"; rng:random.Random=field(init=False)
    victims:list=field(default_factory=list); flood:list=field(default_factory=list)
    hospitals:list=field(default_factory=list); depots:list=field(default_factory=list); teams:list=field(default_factory=list)
    history:list=field(default_factory=list); log:list=field(default_factory=list); pending_decision:dict|None=None
    rescued_total:int=0; response_times:list=field(default_factory=list); lessons:list=field(default_factory=list)
    # Performance design: LLM coordination is expensive, so it runs only on
    # coordination ticks (see coordination_due). Its strategy persists here and
    # is reused by the fast rule path on every other tick.
    last_strategy:list=field(default_factory=list); last_coordination_tick:int=0
    ticks_since_coordination:int=0; force_coordination:bool=False
    def __post_init__(self):
        self.rng=random.Random(self.seed); self.reset()
    def reset(self):
        self.tick=0; self.status="idle"; self.history=[]; self.log=[]; self.pending_decision=None; self.rescued_total=0; self.response_times=[]; self.lessons=[]
        self.last_strategy=[]; self.last_coordination_tick=0; self.ticks_since_coordination=0; self.force_coordination=False
        self.flood=[0.05]*len(ZONES)
        self.victims=[]
        for i in range(self.population):
            z=self.rng.choices(range(len(ZONES)),weights=[5,4,3,2,1])[0]
            sev=self.rng.choices([1,2,3,4,5],weights=[30,25,20,15,10])[0]
            self.victims.append(Victim(i,z,ZONES[z]["lat"]+self.rng.uniform(-.02,.02),ZONES[z]["lng"]+self.rng.uniform(-.02,.02),sev,needs_medicine=sev>=4))
        self.hospitals=[{"name":"Civil Hospital","lat":24.859,"lng":67.008,"capacity":40,"occupied":0},{"name":"Jinnah Hospital","lat":24.87,"lng":67.045,"capacity":50,"occupied":0},{"name":"Abbasi Shaheed","lat":24.955,"lng":67.035,"capacity":35,"occupied":0}]
        base=int(100*self.resources_scale)
        self.depots=[{"name":"Central Depot","lat":24.88,"lng":67.02,"food":base,"water":base,"medicine":max(10,base//3)},{"name":"East Depot","lat":24.90,"lng":67.12,"food":base//2,"water":base//2,"medicine":max(5,base//6)}]
        self.teams=[{"id":i,"zone":i%len(ZONES),"busy_until":0,"rescues":0} for i in range(6)]
        self._log("system",f"New simulation started: {self.population} people are waiting in the flood zones. Mode: {self.mode}.")
    def _log(self,agent,msg): self.log.append({"tick":self.tick,"agent":agent,"message":msg})
    def zone_stats(self):
        out=[]
        for zi,z in enumerate(ZONES):
            vs=[v for v in self.victims if v.zone==zi]
            rescued=sum(1 for v in vs if v.status in ("rescued","hospitalized"))
            out.append({"zone":z["name"],"population":len(vs),"rescued":rescued,"waiting":sum(1 for v in vs if v.status=="waiting"),"critical":sum(1 for v in vs if v.status=="waiting" and v.severity>=4),"flood_level":round(self.flood[zi],3),"rescued_ratio":round(rescued/len(vs),3) if vs else 0})
        return out
    def metrics(self):
        zs=self.zone_stats(); waiting=[v for v in self.victims if v.status=="waiting"]
        return {"tick":self.tick,"rescued":self.rescued_total,"waiting":len(waiting),"critical_waiting":sum(1 for v in waiting if v.severity>=4),
        "avg_response_time":round(sum(self.response_times)/len(self.response_times),2) if self.response_times else 0,
        "resources":{"food":sum(d["food"] for d in self.depots),"water":sum(d["water"] for d in self.depots),"medicine":sum(d["medicine"] for d in self.depots)},
        "hospital_occupancy":round(sum(h["occupied"] for h in self.hospitals)/max(1,sum(h["capacity"] for h in self.hospitals)),3),
        "fairness_jain":jain_fairness([z["rescued_ratio"] for z in zs]),"fairness_gini":gini([z["rescued_ratio"] for z in zs]),"zones":zs}
    def step(self):
        if self.pending_decision: self.status="paused_decision"; return self.state()
        self.status="running"; self.tick+=1
        # flood spreads from river zones outward
        for zi,z in enumerate(ZONES):
            spread=self.flood_intensity*0.12*math.exp(-z["river_distance"]/2.5)
            self.flood[zi]=min(1.0,self.flood[zi]+spread)
            if self.flood[zi]>0.4:  # new victims become critical/waiting severity up
                for v in self.victims:
                    if v.zone==zi and v.status=="waiting" and self.rng.random()<0.05: v.severity=min(5,v.severity+1); v.needs_medicine=True
        waiting=[v for v in self.victims if v.status=="waiting"]
        for v in waiting: v.wait_ticks+=1
        # Scarce medicine conflict -> HITL in reliefnet mode (once, tick>=3, if critical in >=2 zones and medicine low)
        med=sum(d["medicine"] for d in self.depots); crit_zones={v.zone for v in waiting if v.severity>=5}
        if self.mode=="reliefnet" and self.tick>=3 and len(crit_zones)>=2 and med<15 and not getattr(self,"_hitl_done",False):
            self._hitl_done=True
            self.force_coordination=True  # HITL conflict -> full LLM coordination after the human decision
            self.pending_decision={"id":"dec-1","type":"scarce_medicine","message":"There is very little medicine left, and very sick people are waiting in more than one zone. Approve = give the medicine first to the zone with the most very sick people. Reject = share the medicine fairly between all the zones.","options":["approve_severity_first","reject_fair_distribution"]}
            self.status="paused_decision"; self._log("coordinator","Stopped and waiting: medicine is almost finished, so a human must choose where it goes first."); return self.state()
        # ordering strategy
        if self.mode=="baseline": ordered=sorted(waiting,key=lambda v:v.id)
        else: ordered=sorted(waiting,key=lambda v:(-v.severity, v.wait_ticks*-0.1 if False else 0, -v.wait_ticks))
        capacity=8  # rescues per tick
        for v in ordered[:capacity]:
            team=min(self.teams,key=lambda t:t["rescues"])
            v.status="rescued"; v.assigned_tick=self.tick; self.rescued_total+=1; self.response_times.append(v.wait_ticks); team["rescues"]+=1; team["zone"]=v.zone
            # consume supplies
            for d in self.depots:
                if d["food"]>0 and v.needs_food: d["food"]-=1
                if d["water"]>0 and v.needs_water: d["water"]-=1
                if d["medicine"]>0 and v.needs_medicine: d["medicine"]-=1
                break
            # hospital for critical
            if v.severity>=4:
                hs=[h for h in self.hospitals if h["occupied"]<h["capacity"]]
                if hs: hs[0]["occupied"]+=1; v.status="hospitalized"
        m=self.metrics(); self.history.append(m)
        lesson=(f"Tick {self.tick} done. {m['rescued']} people rescued so far. "
                f"Fairness is {m['fairness_jain']:.2f} out of 1 ({fairness_word(m['fairness_jain'])}). "
                f"{m['critical_waiting']} very sick people are still waiting for help.")
        self.lessons.append(lesson); self._log("monitor",lesson)
        return self.state()
    def approve(self,approve_bool:bool):
        if not self.pending_decision: return self.state()
        self._log("human",("You approved: the medicine goes first to the zone with the most very sick people." if approve_bool else "You said no: the medicine will be shared fairly between all zones."))
        self.pending_decision=None; self.status="running"; self.force_coordination=True; return self.state()
    # --- Coordination scheduling (performance design) ---
    def next_coordination_tick(self):
        return ((self.tick//5)+1)*5
    def coordination_due(self):
        """(due, reason): full LLM coordination runs ONLY on coordination ticks —
        every 5th tick, when fairness (Jain) drops below 0.85, or after a HITL
        scarce-resource conflict. Every other tick uses the fast rule path."""
        if self.mode!="reliefnet": return (False,"baseline-mode")
        if self.force_coordination: return (True,"hitl-conflict")
        if self.tick>0 and self.tick%5==0: return (True,"scheduled-every-5")
        if self.history:
            cur=self.history[-1].get("fairness_jain",1)
            prev=self.history[-2].get("fairness_jain",1) if len(self.history)>=2 else 1.0
            if prev>=0.85 and cur<0.85: return (True,"fairness-drop")
        return (False,"fast-tick")
    def apply_coordination(self,result,llm:bool,reason:str=""):
        """Record a coordination result in the activity log and persist the
        LLM strategy so fast ticks can reuse it."""
        for a in result.get("actions",[]):
            agent,_,msg=str(a).partition(": ")
            self._log(agent or "coordinator", msg or str(a))
        for e in result.get("events",[]): self._log("llm",e)
        for l in result.get("lessons",[]):
            if l not in self.lessons: self.lessons.append(l)
        if llm:
            self.last_strategy=list(result.get("actions",[])); self.last_coordination_tick=self.tick
            self.ticks_since_coordination=0; self.force_coordination=False
        else:
            self.ticks_since_coordination+=1
    def state(self):
        return {"tick":self.tick,"status":self.status,"mode":self.mode,"centre":{"lat":24.8608,"lng":67.0011},"zones":self.zone_stats(),
        "victims":[{"id":v.id,"zone":v.zone,"lat":v.lat,"lng":v.lng,"severity":v.severity,"status":v.status} for v in self.victims],
        "hospitals":self.hospitals,"depots":self.depots,"teams":self.teams,"metrics":self.metrics(),"history":self.history,"log":self.log[-100:],"pending_decision":self.pending_decision,"lessons":self.lessons[-10:],
        "coordination":{"last_strategy":self.last_strategy,"last_coordination_tick":self.last_coordination_tick,"ticks_since_coordination":self.ticks_since_coordination,"next_coordination_tick":self.next_coordination_tick()}}
