
from app.simulation import Simulation
def test_tick_advances_and_rescues():
    s=Simulation(population=50, seed=1); s._hitl_done=True
    for _ in range(5): s.step()
    assert s.tick==5 and s.rescued_total>0 and len(s.history)==5
def test_flood_spreads_more_near_river():
    s=Simulation(population=20, flood_intensity=0.9, seed=2)
    for _ in range(5): s.step()
    assert s.flood[0]>=s.flood[-1]
