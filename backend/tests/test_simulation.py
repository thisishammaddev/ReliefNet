
from app.simulation import Simulation
def test_tick_advances_and_rescues():
    s=Simulation(population=50, seed=1); s._hitl_done=True
    for _ in range(5): s.step()
    assert s.tick==5 and s.rescued_total>0 and len(s.history)==5
def test_flood_spreads_more_near_river():
    s=Simulation(population=20, flood_intensity=0.9, seed=2)
    for _ in range(5): s.step()
    assert s.flood[0]>=s.flood[-1]
def test_supplies_all_decrease_over_15_ticks():
    # Bug: consumption only ever drained the FIRST depot (unconditional
    # break), so totals froze at the second depot's starting stock.
    s=Simulation(population=120, seed=42); s._hitl_done=True
    start=s.metrics()["resources"]
    for _ in range(15): s.step()
    now=s.metrics()["resources"]
    assert now["food"]<start["food"] and now["water"]<start["water"] and now["medicine"]<start["medicine"]
def test_medicine_can_fall_below_old_floor_of_16():
    # The old freeze left medicine stuck at exactly 16 (East Depot's start).
    s=Simulation(population=300, flood_intensity=1.0, seed=42); s._hitl_done=True
    for _ in range(30): s.step()
    assert s.metrics()["resources"]["medicine"]<16
def test_baseline_also_consumes_supplies():
    s=Simulation(population=120, seed=42, mode="baseline")
    start=s.metrics()["resources"]
    for _ in range(15): s.step()
    now=s.metrics()["resources"]
    assert now["food"]<start["food"] and now["water"]<start["water"] and now["medicine"]<start["medicine"]
def test_scarce_medicine_decision_fires_in_big_run():
    # 300 people, flood 1.0: medicine must run low mid-run and pause for the
    # human decision (roughly ticks 15-30, never in the first few ticks).
    s=Simulation(population=300, flood_intensity=1.0, seed=42)
    fired=None
    for _ in range(35):
        s.step()
        if s.pending_decision: fired=s.tick; break
    assert fired is not None and 10<=fired<=30
def test_compare_brains_differ_on_critical_rescue():
    # The two modes share rescue capacity, so totals may tie — but ReliefNet
    # (severity first) must rescue far more very sick people, faster.
    out={}
    for mode in ("baseline","reliefnet"):
        sim=Simulation(population=300, flood_intensity=1.0, mode=mode, seed=42); sim._hitl_done=True
        for _ in range(15):
            if sim.pending_decision: sim.approve(True)
            sim.step()
        out[mode]=sim.metrics()
    assert out["reliefnet"]["critical_rescued"]>out["baseline"]["critical_rescued"]
    assert out["reliefnet"]["avg_critical_response_time"]<out["baseline"]["avg_critical_response_time"]
    assert out["reliefnet"]["critical_fairness_jain"]>out["baseline"]["critical_fairness_jain"]
