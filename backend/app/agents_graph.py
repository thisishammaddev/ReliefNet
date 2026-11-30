from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict, List, Dict
from .llm_factory import llm_text, MockLLM, pop_llm_events
try:
    from langgraph.graph import StateGraph, END
    from langgraph.types import interrupt, Command
    HAS_LG = True
except Exception:
    HAS_LG = False

# The four LLM-advised roles, in coordinator order. Prompts are written as
# plain everyday tasks and double as the MockLLM routing keys (each contains
# its role keyword), so offline/rule messages stay role-appropriate.
ROLE_PROMPTS = [
    ("coordinator", "You are the coordinator, the team leader for flood rescue. Some zones have many people waiting, and some people are very sick. In one super simple sentence, say your plan: which zones get help first, and why."),
    ("rescue", "You are on the rescue team. In one super simple sentence, say who you rescue first and where they are."),
    ("supply", "You are on the supply team. You hand out food, water and medicine. In one super simple sentence, say who gets supplies first and what you keep saved for later."),
    ("hospital", "You are on the hospital team. In one super simple sentence, say who gets a hospital bed first and which hospital they go to."),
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
        if s.get("unfair"):
            lesson = f"Tick {s.get('tick')} check: help was not shared fairly enough, so the team talked again and made a fairer plan."
        else:
            lesson = f"Tick {s.get('tick')} check: help was shared fairly, so the team kept the same plan."
        return {"lessons": list(s.get("lessons", [])) + [lesson]}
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


def _plain_strategy(action):
    """Strip the leading 'role: ' label from a stored coordination action so
    the reused plan reads as one plain sentence in the activity feed."""
    head, sep, tail = str(action).partition(": ")
    if sep and head.strip().lower() in {r for r, _ in ROLE_PROMPTS}:
        return tail
    return str(action)


def run_fast_coordination(tick, metrics, last_strategy=None, next_coordination_tick=None):
    """Fast rule-based coordination for non-coordination ticks. NO LLM calls.

    Reuses the deterministic MockLLM rule messages and the strategy persisted
    from the last LLM coordination tick, so the agent activity log still shows
    every role acting — clearly labelled as the fast rule path. The suffix
    keeps the exact "(fast rule path" wording the dashboard uses to detect
    and grey out these entries.
    """
    mock = MockLLM()
    nxt = next_coordination_tick if next_coordination_tick is not None else tick + 1
    suffix = f"(fast rule path — quick step using the last plan; LLM coordination on tick {nxt})"
    actions = []
    for role, prompt in ROLE_PROMPTS:
        msg = mock.invoke(prompt).content
        if role == "coordinator" and last_strategy:
            plan = _plain_strategy(last_strategy[0])
            if plan:
                msg = f"{msg} Using the same plan as the last team talk: {plan}"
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
        ans = interrupt({"question": "Medicine is almost finished. Give it first to the zone with the most very sick people?", "options": ["approve", "reject"]})
        return {"approved": str(ans).lower() in ("approve", "true", "yes"), "decision": str(ans)}

    def build_hitl_graph(checkpointer=None):
        g = StateGraph(HITLState)
        g.add_node("ask", _hitl_node)
        g.set_entry_point("ask")
        g.add_edge("ask", END)
        return g.compile(checkpointer=checkpointer)
