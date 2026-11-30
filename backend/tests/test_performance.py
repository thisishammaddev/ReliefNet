import time

from fastapi.testclient import TestClient

import app.main as main
from app.main import app
from app import agents_graph, llm_factory
from app.simulation import Simulation

c = TestClient(app)


# --- Fix 1: fast path makes NO LLM calls -------------------------------------

def test_fast_coordination_makes_no_llm_call(monkeypatch):
    def forbidden(prompt, *a, **k):
        raise AssertionError("llm_text must not be called on the fast rule path")
    monkeypatch.setattr(agents_graph, "llm_text", forbidden)
    out = agents_graph.run_fast_coordination(3, {"fairness_jain": 0.9}, ["coordinator: prior strategy"], 5)
    assert out["actions"] and all("fast rule path" in a for a in out["actions"])
    assert any("LLM coordination on tick 5" in a for a in out["actions"])


def test_non_coordination_tick_uses_fast_path_no_llm(monkeypatch):
    coord_calls, llm_calls = [], []
    monkeypatch.setattr(main, "run_coordination",
                        lambda t, m: coord_calls.append(t) or {"actions": [], "lessons": [], "events": []})
    monkeypatch.setattr(agents_graph, "llm_text",
                        lambda p, *a, **k: llm_calls.append(p) or "x")
    sid = c.post("/simulations", json={"population": 30, "mode": "reliefnet"}).json()["id"]
    sim = main.SIMS[sid]
    orig_metrics = sim.metrics
    # Pin fairness high so no fairness-drop trigger fires on tick 1.
    monkeypatch.setattr(sim, "metrics", lambda: {**orig_metrics(), "fairness_jain": 0.95})
    out = c.post(f"/simulations/{sid}/step").json()
    assert out["tick"] == 1
    assert coord_calls == [] and llm_calls == []
    assert any("fast rule path" in e["message"] for e in out["log"])
    assert out["coordination"]["ticks_since_coordination"] == 1


def test_coordination_schedule():
    s = Simulation(population=20, seed=3)
    s.tick = 4
    s.history = [{"fairness_jain": 0.95}]
    assert s.coordination_due() == (False, "fast-tick")
    s.tick = 5
    assert s.coordination_due()[0] is True  # scheduled every-5 tick
    s.tick = 6
    s.history = [{"fairness_jain": 0.95}, {"fairness_jain": 0.80}]
    assert s.coordination_due() == (True, "fairness-drop")
    s.tick = 7
    s.force_coordination = True
    assert s.coordination_due() == (True, "hitl-conflict")
    b = Simulation(population=20, mode="baseline", seed=3)
    b.tick = 10
    assert b.coordination_due()[0] is False  # baseline never coordinates


# --- Fix 2: parallel pre-fetch covers all roles -------------------------------

def test_fetch_advices_covers_all_roles(monkeypatch):
    monkeypatch.setattr(agents_graph, "llm_text", lambda p: f"advice for {p}")
    adv = agents_graph.fetch_advices()
    assert set(adv) == {"coordinator", "rescue", "supply", "hospital"}
    assert all(v.startswith("advice for") for v in adv.values())


# --- Fix 3: LLM timeout falls back gracefully ---------------------------------

def test_llm_text_timeout_falls_back_to_rules(monkeypatch):
    class SlowLLM:
        def invoke(self, prompt):
            time.sleep(2)
            class R:
                content = "slow answer"
            return R()
    monkeypatch.setattr(llm_factory, "get_llm", lambda: SlowLLM())
    llm_factory.pop_llm_events()
    out = llm_factory.llm_text("Rescue prioritise victims", timeout=0.2)
    # Falls back to the plain-English rule message for the rescue role.
    assert "most sick people first" in out
    assert any("timeout" in e for e in llm_factory.pop_llm_events())


# --- Fix 4: batch step endpoint -----------------------------------------------

def test_batch_steps_advances_ticks(monkeypatch):
    monkeypatch.setattr(main, "run_coordination",
                        lambda t, m: {"actions": ["coordinator: stub"], "lessons": [], "events": []})
    sid = c.post("/simulations", json={"population": 30, "mode": "reliefnet"}).json()["id"]
    out = c.post(f"/simulations/{sid}/steps", json={"ticks": 3}).json()
    assert out["tick"] == 3


def test_batch_steps_capped_at_20():
    sid = c.post("/simulations", json={"population": 20, "mode": "baseline"}).json()["id"]
    out = c.post(f"/simulations/{sid}/steps", json={"ticks": 100}).json()
    assert out["tick"] == 20


def test_batch_steps_stops_at_pending_decision():
    sid = c.post("/simulations", json={"population": 20, "mode": "reliefnet"}).json()["id"]
    main.SIMS[sid].pending_decision = {"id": "dec-x", "type": "scarce_medicine", "message": "test"}
    out = c.post(f"/simulations/{sid}/steps", json={"ticks": 5}).json()
    assert out["tick"] == 0 and out["pending_decision"]
