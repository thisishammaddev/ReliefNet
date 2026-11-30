"""Tests for POST /chat (ReliefNet Assistant).

Offline by design: with no GOOGLE_API_KEY / OPENROUTER_API_KEY set, the chat
layer uses its deterministic context-aware rule engine, so these tests pass
with no keys and no network.
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)


@pytest.fixture(autouse=True)
def force_mock_llm(monkeypatch):
    """app/__init__ loads backend/.env (real free keys) at import time, so
    env -u on the pytest command is not enough. Clear the keys per-test:
    llm_factory reads os.environ at call time, so this forces the Mock /
    rule-engine path and keeps these tests deterministic and offline."""
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)


def test_chat_project_question():
    r = c.post("/chat", json={"message": "What is ReliefNet?"})
    assert r.status_code == 200
    j = r.json()
    assert "reliefnet" in j["reply"].lower()
    assert "karachi" in j["reply"].lower()
    assert "agent" in j["reply"].lower()
    assert j["provider"]["free"] is True


def test_chat_unknown_simulation_id_has_no_live_context():
    r = c.post("/chat", json={"message": "What's happening in the simulation right now?",
                              "simulation_id": "no-such-sim-xyz"})
    assert r.status_code == 200
    j = r.json()
    assert j["live"] is False
    assert j["tick"] is None
    assert "no simulation is running" in j["reply"].lower()


def test_chat_live_context_mentions_tick_and_kpis():
    r = c.post("/simulations", json={"population": 40, "mode": "reliefnet"})
    assert r.status_code == 200
    sid = r.json()["id"]
    c.post(f"/simulations/{sid}/step")
    st = c.post(f"/simulations/{sid}/step").json()
    tick = st["tick"]; rescued = st["metrics"]["rescued"]; waiting = st["metrics"]["waiting"]

    r = c.post("/chat", json={"message": "What's happening in the simulation right now?",
                              "simulation_id": sid})
    assert r.status_code == 200
    j = r.json()
    assert j["live"] is True and j["simulation_id"] == sid and j["tick"] == tick
    low = j["reply"].lower()
    assert f"tick {tick}" in low
    assert f"rescued {rescued}" in low
    assert f"waiting {waiting}" in low


def test_chat_zone_and_fairness_questions_use_live_state():
    r = c.post("/simulations", json={"population": 40, "mode": "reliefnet"})
    sid = r.json()["id"]
    c.post(f"/simulations/{sid}/step")

    z = c.post("/chat", json={"message": "Which zone needs help most?", "simulation_id": sid}).json()
    assert z["live"] is True
    zone_names = ["Saddar", "Lyari", "Korangi", "Gulshan", "North Karachi"]
    assert any(n in z["reply"] for n in zone_names)

    f = c.post("/chat", json={"message": "Explain the fairness score", "simulation_id": sid}).json()
    assert "jain" in f["reply"].lower()
    assert "0.85" in f["reply"]


def test_chat_agents_coordination_question():
    r = c.post("/chat", json={"message": "How do the agents coordinate?"})
    assert r.status_code == 200
    low = r.json()["reply"].lower()
    assert "coordinator" in low and "monitor" in low and "langgraph" in low
