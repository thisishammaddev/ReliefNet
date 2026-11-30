"""ReliefNet Assistant — context-aware project chatbot.

POST /chat answers questions about ReliefNet using two layers of context:
1. STATIC knowledge (below): what the project is, its architecture, the
   dashboard, every KPI, and the performance story — facts taken from
   README.md and the code, never invented.
2. LIVE context: when a simulation exists, its current state (tick, KPIs,
   per-zone stats, hospitals, latest agent activity, pending HITL decision,
   LLM-vs-rule path) is injected into the prompt on every message.

Providers are FREE only, via llm_factory.llm_text (Gemini -> OpenRouter free
-> Mock). With no keys (Mock path) — or if a real provider times out and
llm_text falls back to a canned MockLLM line — a deterministic, context-aware
rule engine answers instead, so the bot stays useful fully offline.
"""
import re
from .llm_factory import llm_text, llm_info, get_llm, MockLLM
from .simulation import fairness_word

STATIC_KNOWLEDGE = """
PROJECT: ReliefNet is a Multi-Agent Disaster Management System — a university
semester project for the Agent Based Modeling course (which teaches LangChain
& LangGraph). Research question: how can multiple autonomous agents distribute
limited rescue resources FAIRLY and EFFICIENTLY during a flood, compared with a
traditional first-come-first-served (FIFO) rule system?
SCENARIO: a synthetic flood in Karachi, Pakistan, centred at 24.8608, 67.0011.
5 zones: Saddar (Riverine), Lyari, Korangi, Gulshan-e-Iqbal, North Karachi —
flood spreads outward from the riverine zones. Default scenario: 120 people,
flood intensity 0.35, seed 42. Rescue capacity is 8 rescues per tick.
INFRASTRUCTURE: 3 hospitals (Civil Hospital 40 beds, Jinnah Hospital 50,
Abbasi Shaheed 35), 2 supply depots (Central Depot, East Depot — food, water,
medicine), 6 rescue teams.
ARCHITECTURE: FastAPI backend + React/TypeScript/Leaflet dashboard (REST +
WebSocket live updates). The simulation core follows Mesa's model/agent/step
pattern in pure Python (Mesa is a dependency; the core is kept pure-Python so
Mesa API changes cannot break a run). Victims are cheap rule-based agents —
only the coordinator-level agents use the LLM.
AGENTS (LangGraph): Coordinator -> Rescue -> Supply -> Hospital -> Monitor,
then a Reflection step. The Monitor checks fairness; if Jain's fairness index
drops below 0.85 the graph RE-PLANS (loops back to the Coordinator, max 2
cycles). Human-in-the-loop (HITL): when medicine is scarce
(under 15 kits left) and victims who need medicine are waiting in 2+ zones,
the simulation PAUSES and a human must Approve (prioritise highest-severity
zone) or Reject (distribute fairly) on the dashboard before it resumes.
LLM: free providers only — Google Gemini (primary), OpenRouter free models
(backup), deterministic Mock/rule LLM offline. No paid OpenAI anywhere. Every
real LLM call has a 20s timeout with a rule-based fallback.
PERFORMANCE: a naive design called the LLM per tick and one step took ~80
seconds. Now full LLM coordination runs ONLY on coordination ticks (every 5th
tick, when fairness drops below 0.85, or after a HITL conflict); other ticks
use a fast rule path with zero LLM calls and reuse the last LLM strategy. Role
advices are fetched in parallel. Result: a normal tick takes ~0.3s. The
dashboard Play mode uses a batch endpoint (3 ticks per request). Baseline mode
never calls the LLM.
DASHBOARD: left panel creates a simulation (population, flood intensity,
playback speed, mode: ReliefNet vs Baseline) and controls it (Start, Pause,
Step +1, Step x3, Reset, Run Comparison). The map shows flood zones (bigger/
darker = worse), waiting victims (amber), critical victims (pulsing red,
severity >= 4), rescued/hospitalised (green), hospitals and depots. Panels:
status bar, KPI cards, supplies/hospital strip, rescued & fairness chart,
live agent activity feed (LLM / RULES / FALLBACK badges), and the Comparison
view (Baseline FIFO vs ReliefNet on the same seed for 15 ticks).
METRICS: Tick = simulation step count. Rescued = people rescued so far.
Waiting = people still waiting. Critical waiting = waiting with severity >= 4.
Avg response time = average ticks a rescued person waited. Resources = food /
water / medicine left across both depots. Hospital occupancy = occupied beds /
total beds (125). Jain's fairness index (0-1, 1 = perfectly equal) measures
how evenly the RESCUED RATIO is spread across the 5 zones; Gini (0-1, 0 =
equal) is its inequality counterpart. ReliefNet orders victims by severity
then wait time; Baseline is plain FIFO (by victim id).
""".strip()


def _worst_zone(zones):
    """Zone needing help most: most critical waiting, then most waiting,
    then lowest rescued ratio."""
    if not zones:
        return None
    return max(zones, key=lambda z: (z["critical"], z["waiting"], -z["rescued_ratio"]))


def live_context(sim):
    """Plain-text snapshot of a simulation's CURRENT state for the prompt.
    Returns (text, snapshot_dict). Only real values from the sim — no guesses."""
    st = sim.state()
    m = st["metrics"]
    coord = st["coordination"]
    if sim.tick > 0 and coord["last_coordination_tick"] == sim.tick:
        last_path = "LLM coordination (full LangGraph run)"
    elif sim.tick > 0:
        last_path = "fast rule path (no LLM call; reusing the strategy from the last LLM coordination)"
    else:
        last_path = "none yet (no tick has run)"
    lines = [
        "LIVE SIMULATION STATE (real current values — use these, never invent numbers):",
        f"- Simulation id mode={st['mode']}, status={st['status']}, current tick={st['tick']}.",
        f"- KPIs: rescued={m['rescued']}, waiting={m['waiting']}, critical waiting={m['critical_waiting']}, "
        f"avg response time={m['avg_response_time']} ticks, Jain fairness={m['fairness_jain']}, Gini={m['fairness_gini']}.",
        f"- Resources left: food={m['resources']['food']}, water={m['resources']['water']}, medicine={m['resources']['medicine']}.",
        f"- Hospital occupancy: {round(m['hospital_occupancy'] * 100)}% overall — "
        + ", ".join(f"{h['name']} {h['occupied']}/{h['capacity']} beds" for h in st["hospitals"]) + ".",
        "- Per-zone stats: " + "; ".join(
            f"{z['zone']}: population {z['population']}, rescued {z['rescued']} ({round(z['rescued_ratio'] * 100)}%), "
            f"waiting {z['waiting']}, critical {z['critical']}, flood level {round(z['flood_level'] * 100)}%"
            for z in st["zones"]) + ".",
        f"- Last coordination path used: {last_path}. Last LLM coordination tick={coord['last_coordination_tick']}, "
        f"next scheduled LLM coordination tick={coord['next_coordination_tick']}.",
    ]
    wz = _worst_zone(st["zones"])
    if wz:
        lines.append(f"- Zone needing help most right now: {wz['zone']} (critical waiting={wz['critical']}, waiting={wz['waiting']}, rescued ratio={wz['rescued_ratio']}).")
    if st["pending_decision"]:
        lines.append(f"- PENDING HUMAN DECISION (simulation is paused): {st['pending_decision']['message']} The user must Approve or Reject on the dashboard.")
    else:
        lines.append("- No pending human decision.")
    recent = st["log"][-8:]
    if recent:
        lines.append("- Latest agent activity: " + " | ".join(f"[tick {l['tick']}] {l['agent']}: {l['message']}" for l in recent))
    return "\n".join(lines), {"tick": st["tick"], "status": st["status"], "mode": st["mode"], "metrics": m, "zones": st["zones"]}


NO_SIM_CONTEXT = ("LIVE SIMULATION STATE: no simulation is loaded right now. Tell the user no simulation is "
                  "running yet, that they can create one with 'New Simulation' and press Start on the dashboard, "
                  "and still answer project questions from the static knowledge.")


# ---------------- deterministic context-aware fallback (Mock / offline) ----------------

_UR_WORDS = {"kya", "hai", "hain", "mein", "ka", "ki", "ko", "batao", "bataein", "kesy", "kaise", "ho", "rha", "raha", "abhi", "wala", "wali", "kar", "karo", "yeh", "ye", "aur", "nhi", "nahi", "haal", "kuch"}


def _detect_urdu(text):
    if any("\u0600" <= ch <= "\u06FF" for ch in text):
        return True
    words = set(re.findall(r"[a-z]+", text.lower()))
    return len(words & _UR_WORDS) >= 2


def rule_answer(message, sim):
    """Context-aware deterministic answer used when no real LLM is available.
    Answers from static knowledge + the sim's real live values only."""
    q = message.lower()
    ur = _detect_urdu(message)
    snap = None
    if sim is not None:
        _, snap = live_context(sim)
    m = snap["metrics"] if snap else None
    zones = snap["zones"] if snap else []

    def live_line():
        if not snap:
            return ("No simulation is running yet — create one with 'New Simulation' on the left panel and press Start, "
                    "then I can report live numbers.")
        return (f"Right now the simulation is at tick {snap['tick']} ({snap['status']}, mode {snap['mode']}): "
                f"rescued {m['rescued']}, waiting {m['waiting']}, critical waiting {m['critical_waiting']}, "
                f"Jain fairness {m['fairness_jain']}, Gini {m['fairness_gini']}, avg response time {m['avg_response_time']} ticks, "
                f"hospital occupancy {round(m['hospital_occupancy'] * 100)}%, resources left — food {m['resources']['food']}, "
                f"water {m['resources']['water']}, medicine {m['resources']['medicine']}.")

    if any(w in q for w in ["zone", "area", "most help", "worst", "priority", "sab se zyada", "madad"]):
        if snap:
            z = _worst_zone(zones)
            return (f"{z['zone']} needs help most right now: {z['critical']} critical and {z['waiting']} people still waiting, "
                    f"only {round(z['rescued_ratio'] * 100)}% of its {z['population']} people rescued, flood level {round(z['flood_level'] * 100)}%. "
                    f"ReliefNet's severity-first ordering plus the Monitor's fairness re-planning (below Jain 0.85) push teams and supplies toward zones like this.")
        return ("No simulation is running, so there is no live 'worst zone' yet. In the scenario, Saddar (Riverine) and Lyari flood "
                "fastest because they are closest to the river, so they usually need help first. Start a simulation and ask me again for live numbers.")

    if any(w in q for w in ["fairness", "jain", "gini", "fair"]):
        cur = f" In the current simulation it is {m['fairness_jain']} (Gini {m['fairness_gini']})." if snap else ""
        return ("Jain's fairness index (0 to 1, 1 = perfectly equal) measures how evenly the rescued ratio is spread across the "
                f"5 zones — it stops the agents just serving the easiest zone. If it drops below 0.85, the Monitor agent forces the "
                f"LangGraph graph to re-plan. Gini is the opposite view: 0 means perfectly equal.{cur}")

    if any(w in q for w in ["agent", "coordinate", "coordination", "langgraph", "work together", "monitor"]):
        return ("Five coordinator-level agents run as a LangGraph graph: Coordinator -> Rescue -> Supply -> Hospital -> Monitor, "
                "then a Reflection step. Rescue prioritises by severity, Supply allocates food/water/medicine, Hospital assigns beds, "
                "and the Monitor checks Jain fairness — below 0.85 it loops back to the Coordinator to re-plan (max 2 cycles). "
                "Full LLM coordination runs only every 5th tick (or on a fairness drop / after a human decision); other ticks use a "
                "fast rule path reusing the last strategy, which is why a tick takes ~0.3s instead of ~80s.")

    if any(w in q for w in ["hospital", "bed", "occupancy"]):
        if snap:
            hosp = live_context(sim)[0]
            occ = [l for l in hosp.split("\n") if "Hospital occupancy" in l]
            return (occ[0].replace("- ", "") if occ else live_line())
        return ("There are 3 hospitals — Civil Hospital (40 beds), Jinnah Hospital (50) and Abbasi Shaheed (35), 125 beds total. "
                "Critical victims (severity >= 4) are hospitalised after rescue when a bed is free. Start a simulation to see live occupancy.")

    if any(w in q for w in ["resource", "supply", "supplies", "food", "water", "medicine", "depot"]):
        if snap:
            return (f"Resources left across the 2 depots (Central Depot and East Depot): food {m['resources']['food']}, "
                    f"water {m['resources']['water']}, medicine {m['resources']['medicine']}. {live_line()}")
        return ("Supplies live in 2 depots — Central Depot and East Depot — holding food, water and medicine. Each rescue consumes "
                "supplies, and when medicine runs scarce with critical victims in multiple zones, the simulation pauses for a human "
                "Approve/Reject decision. Start a simulation for live stock levels.")

    if any(w in q for w in ["hitl", "human", "approve", "reject", "decision", "paused"]):
        extra = ""
        if sim is not None and sim.pending_decision:
            extra = f" Right now the simulation IS paused for a decision: {sim.pending_decision['message']}"
        return ("Human-in-the-loop: when medicine is scarce and victims who need medicine are waiting in 2+ zones, the simulation pauses and the "
                "dashboard asks a human to Approve (prioritise the highest-severity zone) or Reject (distribute fairly). "
                "After the decision, a full LLM coordination runs on the next tick." + extra)

    if any(w in q for w in ["baseline", "compare", "comparison", "fifo", "vs"]):
        return ("The Comparison view runs Baseline vs ReliefNet on the same seed for 15 ticks. Baseline is plain FIFO — victims are "
                "served in id order, no coordinator, no LLM. ReliefNet orders by severity and wait time and re-plans for fairness, "
                "so it typically rescues more critical victims with a higher Jain fairness score. Press 'Run Comparison' on the dashboard to see the chart.")

    if any(w in q for w in ["fast", "slow", "performance", "speed", "80", "tick take"]):
        return ("A naive design called the LLM 5-6 times per tick, so one step took ~80 seconds on a free provider. ReliefNet now "
                "runs full LLM coordination only on coordination ticks (every 5th tick, fairness drop below 0.85, or after a HITL "
                "conflict), fetches role advices in parallel with a 20s timeout + rule fallback, and reuses the last strategy on fast "
                "rule ticks — a normal tick takes ~0.3s.")

    if any(w in q for w in ["dashboard", "how to use", "start", "control", "button", "use the"]):
        return ("On the left panel: set population and flood intensity, pick a mode (ReliefNet = LLM coordinator, Baseline = FIFO "
                "rules), then 'New Simulation' and Start. Step +1 / Step x3 advance manually, Pause/Reset do what they say, and 'Run "
                "Comparison' charts Baseline vs ReliefNet. The map, KPI cards, agent activity feed and fairness chart all update live.")

    if any(w in q for w in ["happening", "right now", "status", "current", "situation", "update", "progress", "haal", "abhi"]):
        return live_line() + (" The zone needing help most is " + _worst_zone(zones)["zone"] + "." if snap else "")

    if any(w in q for w in ["what is reliefnet", "what is this", "about", "project", "reliefnet kya"]) or q.strip() in ("hi", "hello", "hey", "salam", "aoa"):
        base = ("ReliefNet is a multi-agent disaster management system — a university Agent Based Modeling course project. It simulates "
                "a flood in Karachi (5 zones, 3 hospitals, 2 depots, 6 rescue teams) where LangGraph agents (Coordinator, Rescue, Supply, "
                "Hospital, Monitor) distribute limited resources fairly and efficiently, and compares that against a plain FIFO baseline. ")
        return base + (live_line() if snap else "No simulation is running yet — create one on the dashboard and I can walk you through it live.")

    if snap:
        return ("Here is the live picture: " + live_line() + " Ask me about the worst-hit zone, the fairness score, hospital beds, "
                "supplies, or how the agents coordinate and I will answer from the project and its live state.")
    return ("I can explain ReliefNet (a multi-agent flood-response simulation for Karachi built with LangGraph), its agents, metrics "
            "like Jain fairness, the dashboard, and its Baseline-vs-ReliefNet comparison. No simulation is running yet — start one "
            "on the dashboard and I can also report live tick-by-tick numbers.")


_CANNED_MOCK_LINES = None


def _canned_mock_lines():
    """The fixed sentences MockLLM can return. llm_text falls back to one of
    these when a real provider times out or fails, and the chat prompt (which
    mentions the Coordinator etc.) routes MockLLM to the coordinator strategy
    sentence. Chat must never present one of these as an 'answer' — they are
    agent strategy lines, not chat replies. (The old detection looked for a
    'MockLLM:' prefix, but the plain-English rewrite removed that prefix from
    MockLLM's output, so the fallback leaked through as the chat answer —
    that was the 'chat always replies with the rescue-teams sentence' bug.)"""
    global _CANNED_MOCK_LINES
    if _CANNED_MOCK_LINES is None:
        probes = ["coordinator plan", "rescue plan", "supply plan", "hospital plan", "monitor fairness", "help"]
        _CANNED_MOCK_LINES = {MockLLM().invoke(p).content.strip() for p in probes}
    return _CANNED_MOCK_LINES


def live_number_answer(message, sim):
    """Deterministic answers for questions about LIVE numbers — supplies,
    rescued, waiting, critical, fairness, hospitals, worst zone, tick.

    Answered straight from the simulation's real current state, BEFORE any
    LLM call, so the numbers are always the true ones and the reply can
    never be a stored strategy sentence. Returns None when the question is
    not about live numbers (the LLM / rule path then handles it)."""
    q = message.lower()
    wants_supplies = any(w in q for w in ["medicine", "food", "water", "suppl", "stock", "resource", "depot"])
    wants_critical = "critical" in q or "very sick" in q
    wants_rescued = "rescu" in q or "saved" in q
    wants_waiting = "waiting" in q
    wants_fairness = "fair" in q
    wants_hospital = "hospital" in q or "bed" in q
    wants_worst_zone = "worst" in q or ("zone" in q and any(w in q for w in ["most", "need", "bad", "hit"]))
    wants_tick = "tick" in q
    if not any([wants_supplies, wants_critical, wants_rescued, wants_waiting,
                wants_fairness, wants_hospital, wants_worst_zone, wants_tick]):
        return None
    if sim is None:
        return ("No simulation is running yet, so there are no live numbers to report. "
                "First create one: set the population and flood level on the left panel, press "
                "'New Simulation', then press Start. After that, ask me again and I will give you the real numbers.")
    st = sim.state(); m = st["metrics"]; r = m["resources"]
    if wants_supplies:
        d = st["depots"]
        return (f"Right now: medicine {r['medicine']} kits, food {r['food']}, water {r['water']} left. "
                f"Central Depot has medicine {d[0]['medicine']}, food {d[0]['food']}, water {d[0]['water']}; "
                f"East Depot has medicine {d[1]['medicine']}, food {d[1]['food']}, water {d[1]['water']}.")
    if wants_critical:
        return (f"Right now {m['critical_waiting']} very sick (critical) people are still waiting for help. "
                f"In total {m['waiting']} people are still waiting, and {m['rescued']} people have been rescued so far.")
    if wants_rescued:
        return (f"So far {m['rescued']} people have been rescued. {m['waiting']} people are still waiting, "
                f"and {m['critical_waiting']} of them are very sick (critical).")
    if wants_waiting:
        return (f"Right now {m['waiting']} people are still waiting for help. {m['critical_waiting']} of them are "
                f"very sick (critical), and {m['rescued']} people have already been rescued.")
    if wants_fairness:
        f = m["fairness_jain"]
        return (f"The fairness score (Jain) is {f} out of 1, so help is being shared in a {fairness_word(f)} way. "
                f"1 is the best score — it means every zone is getting its fair share of rescues. "
                f"If the score falls below 0.85, the Checker (Monitor) agent makes the team plan again.")
    if wants_hospital:
        total_cap = sum(h["capacity"] for h in st["hospitals"]); total_occ = sum(h["occupied"] for h in st["hospitals"])
        parts = ", ".join(f"{h['name']} {h['occupied']} of {h['capacity']} beds used" for h in st["hospitals"])
        return f"Hospital beds right now: {total_occ} of {total_cap} beds are being used. {parts}."
    if wants_worst_zone:
        z = _worst_zone(st["zones"])
        return (f"{z['zone']} needs help most right now: {z['critical']} very sick people and {z['waiting']} people "
                f"in total are still waiting there, and only {round(z['rescued_ratio'] * 100)}% of its people have been rescued.")
    return (f"The simulation is at tick {st['tick']} now (status: {st['status']}). "
            f"So far {m['rescued']} people have been rescued and {m['waiting']} are still waiting.")


def chat_reply(message, sim=None, history=None):
    """Build the full context prompt and answer one chat message.

    Live-number questions -> live_number_answer() from the real state (first).
    Other questions: real (free) LLM -> llm_text with static + live context
    injected. Mock/offline, or a canned MockLLM fallback line -> rule_answer()."""
    num = live_number_answer(message, sim)
    if num is not None:
        return num, (live_context(sim)[1] if sim is not None else None)
    live_text, snap = live_context(sim) if sim is not None else (NO_SIM_CONTEXT, None)
    hist_text = ""
    for turn in (history or [])[-6:]:
        role = str(turn.get("role", "user"))[:20]
        content = " ".join(str(turn.get("content", "")).split())[:300]
        if content:
            hist_text += f"\n{role}: {content}"
    prompt = (
        "You are the ReliefNet Assistant, a chatbot embedded in the ReliefNet dashboard. "
        "Answer helpfully and concisely — a few short sentences or a short bullet list, no essays. "
        "Use SUPER SIMPLE everyday English that anyone can understand. "
        "Reply in the same language the user used (if they write Roman Urdu/Hindi mix, reply in that mix; otherwise English). "
        "Use ONLY the facts below; for live numbers use ONLY the live state — never invent numbers.\n\n"
        f"PROJECT KNOWLEDGE:\n{STATIC_KNOWLEDGE}\n\n{live_text}\n"
        + (f"\nRECENT CONVERSATION:{hist_text}\n" if hist_text else "")
        + f"\nUSER QUESTION: {message}\n\nYour answer:"
    )
    llm = get_llm()
    if isinstance(llm, MockLLM):
        return rule_answer(message, sim), snap
    reply = llm_text(prompt, agent_style=False)
    if not reply or reply.startswith("MockLLM:") or reply.strip() in _canned_mock_lines():
        # Real provider timed out / errored and llm_text fell back to a canned
        # MockLLM strategy line — answer deterministically from context instead.
        return rule_answer(message, sim), snap
    return reply, snap
