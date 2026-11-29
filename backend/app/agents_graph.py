
from typing import TypedDict, List
from .llm_factory import llm_text
try:
    from langgraph.graph import StateGraph, END
    from langgraph.types import interrupt, Command
    HAS_LG=True
except Exception: HAS_LG=False
class AgentState(TypedDict, total=False):
    tick:int; metrics:dict; actions:List[str]; lessons:List[str]; unfair:bool; cycles:int
def _node(name, prompt):
    def fn(s):
        acts=list(s.get("actions",[])); acts.append(f"{name}: {llm_text(prompt)}"); return {"actions":acts}
    return fn
def build_coordination_graph():
    if not HAS_LG: return None
    g=StateGraph(AgentState)
    g.add_node("coordinator",_node("coordinator","Coordinate rescue supply hospital agents"))
    g.add_node("rescue",_node("rescue","Rescue prioritise victims"))
    g.add_node("supply",_node("supply","Supply allocate food water medicine"))
    g.add_node("hospital",_node("hospital","Hospital assign beds"))
    def monitor(s):
        m=s.get("metrics",{}); unfair=m.get("fairness_jain",1)<0.85
        return {"unfair":unfair,"cycles":s.get("cycles",0)+(1 if unfair else 0)}
    def reflect(s):
        return {"lessons":list(s.get("lessons",[]))+[f"Reflection tick {s.get('tick')}: fairness monitored, replanned={s.get('unfair')}"]}
    g.add_node("monitor",monitor); g.add_node("reflect",reflect)
    g.set_entry_point("coordinator"); g.add_edge("coordinator","rescue"); g.add_edge("rescue","supply"); g.add_edge("supply","hospital"); g.add_edge("hospital","monitor")
    g.add_conditional_edges("monitor",lambda s: "coordinator" if s.get("unfair") and s.get("cycles",0)<2 else "reflect", {"coordinator":"coordinator","reflect":"reflect"})
    g.add_edge("reflect",END); return g.compile()
def run_coordination(tick,metrics):
    graph=build_coordination_graph()
    if graph is None: return {"actions":["fallback: rule agents ran without LangGraph"],"lessons":[]}
    return graph.invoke({"tick":tick,"metrics":metrics,"actions":[],"lessons":[],"cycles":0})
# HITL demo graph using real interrupt()
try:
    from langgraph.checkpoint.sqlite import SqliteSaver  # noqa
except Exception: pass
if HAS_LG:
    class HITLState(TypedDict, total=False):
        decision:str; approved:bool
    def _hitl_node(s):
        ans=interrupt({"question":"Approve scarce medicine to highest-severity zone?","options":["approve","reject"]})
        return {"approved": str(ans).lower() in ("approve","true","yes"), "decision":str(ans)}
    def build_hitl_graph(checkpointer=None):
        g=StateGraph(HITLState); g.add_node("ask",_hitl_node); g.set_entry_point("ask"); g.add_edge("ask",END); return g.compile(checkpointer=checkpointer)
