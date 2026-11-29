
from fastapi.testclient import TestClient
from app.main import app
c=TestClient(app)
def test_health(): assert c.get("/health").json()["status"]=="ok"
def test_lifecycle():
    r=c.post("/simulations", json={"population":40,"mode":"reliefnet"}); assert r.status_code==200; sid=r.json()["id"]
    assert c.post(f"/simulations/{sid}/step").json()["tick"]>=1
    assert c.get(f"/simulations/{sid}/metrics").status_code==200
    assert c.get(f"/simulations/{sid}/state").status_code==200
    cmp=c.post("/compare", json={"ticks":3,"population":30}); assert cmp.status_code==200 and "baseline" in cmp.json()
