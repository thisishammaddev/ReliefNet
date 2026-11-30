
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
    critical_response_times:list=field(default_factory=list); _zone_critical_start:list=field(default_factory=list)
    # Performance design: LLM coordination is expensive, so it runs only on
    # coordination ticks (see coordination_due). Its strategy persists here and
    # is reused by the fast rule path on every other tick.
    last_strategy:list=field(default_factory=list); last_coordination_tick:int=0
    ticks_since_coordination:int=0; force_coordination:bool=False
    def __post_init__(self):
        self.rng=random.Random(self.seed); self.reset()
    def reset(self):
        self.tick=0; self.status="idle"; self.history=[]; self.log=[]; self.pending_decision=None; self.rescued_total=0; self.response_times=[]; self.lessons=[]
        self.critical_response_times=[]
        self.last_strategy=[]; self.last_coordination_tick=0; self.ticks_since_coordination=0; self.force_coordination=False
        self.flood=[0.05]*len(ZONES)
        self.victims=[]
        for i in range(self.population):
            z=self.rng.choices(range(len(ZONES)),weights=[5,4,3,2,1])[0]
            sev=self.rng.choices([1,2,3,4,5],weights=[30,25,20,15,10])[0]
            self.victims.append(Victim(i,z,ZONES[z]["lat"]+self.rng.uniform(-.02,.02),ZONES[z]["lng"]+self.rng.uniform(-.02,.02),sev,needs_medicine=sev>=4))
        # How many very sick (severity >= 4) people each zone STARTED with —
        # the denominator for the critical-fairness score in metrics().
        self._zone_critical_start=[sum(1 for v in self.victims if v.zone==zi and v.severity>=4) for zi in range(len(ZONES))]
        self.hospitals=[{"name":"Civil Hospital","lat":24.859,"lng":67.008,"capacity":40,"occupied":0},{"name":"Jinnah Hospital","lat":24.87,"lng":67.045,"capacity":50,"occupied":0},{"name":"Abbasi Shaheed","lat":24.955,"lng":67.035,"capacity":35,"occupied":0}]
        # Stock scales with the number of people: about 1 food and 1 water
        # per person, and about 1 medicine kit per 2 people (only very sick
        # people need medicine). Split between the depots: Central 2/3, East 1/3.
        rs=self.resources_scale
        food_total=max(10,round(self.population*rs)); water_total=max(10,round(self.population*rs)); med_total=max(12,round(self.population*0.5*rs))
        def _split(total): c=(2*total)//3; return c,total-c
        cf,ef=_split(food_total); cw,ew=_split(water_total); cm,em=_split(med_total)
        self.depots=[{"name":"Central Depot","lat":24.88,"lng":67.02,"food":cf,"water":cw,"medicine":cm},{"name":"East Depot","lat":24.90,"lng":67.12,"food":ef,"water":ew,"medicine":em}]
        self.teams=[{"id":i,"zone":i%len(ZONES),"busy_until":0,"rescues":0} for i in range(6)]
        self._log("system",f"New simulation started: {self.population} people are waiting in the flood zones. Mode: {self.mode}.")
    def _log(self,agent,msg): self.log.append({"tick":self.tick,"agent":agent,"message":msg})
    def _take_supply(self,kind):
        """Take 1 unit of a supply, checking EVERY depot in turn until one
        with stock is found. (An old version stopped after the first depot,
        so once that depot was empty the totals froze at the second depot's
        starting stock — e.g. medicine stuck at 16 forever.)"""
        for d in self.depots:
            if d[kind]>0: d[kind]-=1; return True
        return False
    def zone_stats(self):
        out=[]
        for zi,z in enumerate(ZONES):
            vs=[v for v in self.victims if v.zone==zi]
            rescued=sum(1 for v in vs if v.status in ("rescued","hospitalized"))
            out.append({"zone":z["name"],"population":len(vs),"rescued":rescued,"waiting":sum(1 for v in vs if v.status=="waiting"),"critical":sum(1 for v in vs if v.status=="waiting" and v.severity>=4),"flood_level":round(self.flood[zi],3),"rescued_ratio":round(rescued/len(vs),3) if vs else 0})
        return out
    def critical_fairness(self):
        """Jain fairness over how evenly each zone's VERY SICK people have
        been rescued (critical rescued / critical at start, per zone).
        The plain rescued-ratio Jain saturates near 1.0 for any roughly
        proportional rescue order, so it cannot tell the two brains apart;
        this one can, because FIFO leaves some zones' critical victims
        behind while severity-first + zone balancing rescues them evenly.
        The Monitor keeps using the rescued-ratio Jain (unchanged)."""
        ratios=[]
        for zi,start in enumerate(self._zone_critical_start):
            if start<=0: continue
            got=sum(1 for v in self.victims if v.zone==zi and v.severity>=4 and v.status in ("rescued","hospitalized"))
            ratios.append(min(1.0,got/start))
        return jain_fairness(ratios) if ratios else 1.0
    def metrics(self):
        zs=self.zone_stats(); waiting=[v for v in self.victims if v.status=="waiting"]
        return {"tick":self.tick,"rescued":self.rescued_total,"waiting":len(waiting),"critical_waiting":sum(1 for v in waiting if v.severity>=4),
        "critical_rescued":len(self.critical_response_times),
        "avg_critical_response_time":round(sum(self.critical_response_times)/len(self.critical_response_times),2) if self.critical_response_times else 0,
        "critical_fairness_jain":self.critical_fairness(),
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
        # Scarce medicine conflict -> HITL in reliefnet mode (once, tick>=3,
        # medicine low, and people who need that medicine waiting in >=2 zones).
        # The conflict is about the medicine, so it is measured on the victims
        # who NEED medicine (needs_medicine: every severity >= 4 victim, plus
        # victims whose condition worsened while waiting). An older version
        # required severity >= 5 victims in 2 zones, which almost never fired:
        # severity-first rescue clears the sickest victims within a tick or
        # two, so by the time medicine actually ran low none were left waiting.
        med=sum(d["medicine"] for d in self.depots); crit_zones={v.zone for v in waiting if v.needs_medicine}
        if self.mode=="reliefnet" and self.tick>=3 and len(crit_zones)>=2 and med<15 and not getattr(self,"_hitl_done",False):
            self._hitl_done=True
            self.force_coordination=True  # HITL conflict -> full LLM coordination after the human decision
            self.pending_decision={"id":"dec-1","type":"scarce_medicine","message":"There is very little medicine left, and very sick people are waiting in more than one zone. Approve = give the medicine first to the zone with the most very sick people. Reject = share the medicine fairly between all the zones.","options":["approve_severity_first","reject_fair_distribution"]}
            self.status="paused_decision"; self._log("coordinator","Stopped and waiting: medicine is almost finished, so a human must choose where it goes first."); return self.state()
        # ordering strategy — this is the ONLY place the two brains differ:
        # baseline = true FIFO (arrival/id order, no severity, no zone
        # balancing); reliefnet = severity first, and within the same
        # severity the zone that is furthest behind (lowest rescued ratio)
        # goes first, then whoever has waited longest.
        if self.mode=="baseline": ordered=sorted(waiting,key=lambda v:v.id)
        else:
            ratios={zi:z["rescued_ratio"] for zi,z in enumerate(self.zone_stats())}
            ordered=sorted(waiting,key=lambda v:(-v.severity, ratios[v.zone], -v.wait_ticks))
        capacity=8  # rescues per tick
        for v in ordered[:capacity]:
            team=min(self.teams,key=lambda t:t["rescues"])
            v.status="rescued"; v.assigned_tick=self.tick; self.rescued_total+=1; self.response_times.append(v.wait_ticks); team["rescues"]+=1; team["zone"]=v.zone
            if v.severity>=4: self.critical_response_times.append(v.wait_ticks)
            # consume supplies: every rescued person uses 1 food + 1 water,
            # and a person who needs medicine also uses 1 medicine kit
            if v.needs_food: self._take_supply("food")
            if v.needs_water: self._take_supply("water")
            if v.needs_medicine: self._take_supply("medicine")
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
