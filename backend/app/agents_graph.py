from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict, List, Dict
from .llm_factory import llm_text, MockLLM, pop_llm_events
try:
    from langgraph.graph import StateGraph, END
    from langgraph.types import interrupt, Command
    HAS_LG = True
except Exception:
    HAS_LG = False

# The four LLM-advised roles, in coordinator order. Prompts double as the
# MockLLM routing keys, so offline/rule messages stay role-appropriate.
ROLE_PROMPTS = [
    ("coordinator", "Coordinate rescue supply hospital agents"),
    ("rescue", "Rescue prioritise victims"),
    ("supply", "Supply allocate food water medicine"),
    ("hospital", "Hospital assign beds"),
]


def fetch_advices():
    """Fetch all role advices CONCURRENTLY (one thread per role).

    Each call goes through llm_text, which has a hard timeout and a rule-based
    fallback, so the whole pre-fetch costs roughly one LLM call's latency
    instead of 4+ sequential calls. The graph nodes then read advices from
    state — including on monitor re-plan cycles — with no further network calls.
    """
    with ThreadPoolExecutor(max_workers=len(ROLE_PROMPTS), thread_name_prefix="advice") as ex:
        futs = {role: ex.submit(llm_text, prompt) for role, prompt in ROLE_PROMPTS}
        return {role: fut.result() for role, fut in futs.items()}


class AgentState(TypedDict, total=False):
    tick: int; metrics: dict; actions: List[str]; lessons: List[str]; unfair: bool; cycles: int; advices: Dict[str, str]


def _node(name, prompt):
    def fn(s):
        adv = (s.get("advices") or {}).get(name)
        if adv is None:  # graph invoked standalone, without a parallel pre-fetch
            adv = llm_text(prompt)
        acts = list(s.get("actions", []))
        acts.append(f"{name}: {adv}")
        return {"actions": acts}
    return fn


def build_coordination_graph():
    if not HAS_LG:
        return None
    g = StateGraph(AgentState)
    for role, prompt in ROLE_PROMPTS:
        g.add_node(role, _node(role, prompt))

    def monitor(s):
        m = s.get("metrics", {})
        unfair = m.get("fairness_jain", 1) < 0.85
        return {"unfair": unfair, "cycles": s.get("cycles", 0) + (1 if unfair else 0)}

    def reflect(s):
        return {"lessons": list(s.get("lessons", [])) + [f"Reflection tick {s.get('tick')}: fairness monitored, replanned={s.get('unfair')}"]}
    g.add_node("monitor", monitor)
    g.add_node("reflect", reflect)
    g.set_entry_point("coordinator")
    g.add_edge("coordinator", "rescue")
    g.add_edge("rescue", "supply")
    g.add_edge("supply", "hospital")
    g.add_edge("hospital", "monitor")
    g.add_conditional_edges("monitor", lambda s: "coordinator" if s.get("unfair") and s.get("cycles", 0) < 2 else "reflect", {"coordinator": "coordinator", "reflect": "reflect"})
    g.add_edge("reflect", END)
    return g.compile()


def run_coordination(tick, metrics):
    """Full LLM coordination (coordination ticks only).

    Role advices are fetched in parallel first; the LangGraph graph itself —
    supervisor order, monitor fairness check, re-plan cycle, reflection — then
    runs on state with no further sequential LLM calls.
    """
    advices = fetch_advices()
    graph = build_coordination_graph()
    if graph is None:
        actions = [f"{role}: {advices[role]}" for role, _ in ROLE_PROMPTS]
        return {"actions": actions, "lessons": [], "events": pop_llm_events(), "advices": advices}
    out = graph.invoke({"tick": tick, "metrics": metrics, "actions": [], "lessons": [], "cycles": 0, "advices": advices})
    out["events"] = pop_llm_events()
    out["advices"] = advices
    return out


def run_fast_coordination(tick, metrics, last_strategy=None, next_coordination_tick=None):
    """Fast rule-based coordination for non-coordination ticks. NO LLM calls.

    Reuses the deterministic MockLLM rule messages and the strategy persisted
    from the last LLM coordination tick, so the agent activity log still shows
    every role acting — clearly labelled as the fast rule path.
    """
    mock = MockLLM()
    nxt = next_coordination_tick if next_coordination_tick is not None else tick + 1
    suffix = f"(fast rule path — LLM coordination on tick {nxt})"
    actions = []
    for role, prompt in ROLE_PROMPTS:
        msg = mock.invoke(prompt).content
        if role == "coordinator" and last_strategy:
            msg = f"{msg} Reusing strategy from last LLM coordination: {last_strategy[0] if last_strategy else ''}"
        actions.append(f"{role}: {msg} {suffix}")
    return {"actions": actions, "lessons": [], "events": [], "advices": {}}


# HITL demo graph using real interrupt()
try:
    from langgraph.checkpoint.sqlite import SqliteSaver  # noqa
except Exception:
    pass
if HAS_LG:
    class HITLState(TypedDict, total=False):
        decision: str; approved: bool

    def _hitl_node(s):
        ans = interrupt({"question": "Approve scarce medicine to highest-severity zone?", "options": ["approve", "reject"]})
        return {"approved": str(ans).lower() in ("approve", "true", "yes"), "decision": str(ans)}

    def build_hitl_graph(checkpointer=None):
        g = StateGraph(HITLState)
        g.add_node("ask", _hitl_node)
        g.set_entry_point("ask")
        g.add_edge("ask", END)
        return g.compile(checkpointer=checkpointer)
