"""Pulpit Kalkulatora: trasy w trakcie, należności (po terminie / wkrótce) i stan aut - z zapisanych planów."""
from datetime import date

from api import app as api_app
from tests.test_api import client  # noqa: F401  (auto WX 1 z trasą roboczą T0 + T1: 1500 i 1000 EUR, rozładunek 2026-12-03)


def test_dashboard_shows_routes_on_the_road_payments_and_vehicles(client):  # noqa: F811
    c, store, vid = client
    store.save_vehicle(name="WX 2")
    d = c.get("/api/dashboard?scope=group").json()
    assert d["active"] == [] and d["drafts"] == 1 and d["payments"]["overdue"] == [] and d["payments"]["open_total"] == 0      # robocze nie są należnościami
    assert [(v["name"], v["busy"]) for v in d["vehicles"]] == [("WX 1", False), ("WX 2", False)] and d["vehicles"][0]["next_start"] == "2026-12-01"

    route = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    var = route["variant_id"]
    assert c.patch(f"/api/variants/{var}/orders", json={"version": route["version"], "edits": [{"order_id": "T0", "pay_term_days": 30}]}).status_code == 200
    assert c.post(f"/api/routes/{route['route_id']}/status", json={"status": "active"}).status_code == 200
    svc = api_app.service()
    d = svc.dashboard("group", "", date(2027, 1, 10))                       # termin T0: 3.12 + 30 dni = 2.01.2027
    [a] = d["active"]
    assert a["vehicle"] == "WX 1" and a["from"].startswith("DE") and a["to"].startswith("FR") and a["end"] == "2026-12-03" and a["late"] and a["revenue"] == 2500
    p = d["payments"]
    assert [(x["order_id"], x["days"], x["amount"]) for x in p["overdue"]] == [("T0", 8, 1500.0)] and p["overdue_total"] == 1500
    assert p["open_total"] == 2500 and p["no_term"] == 1                                                      # T1 bez terminu płatności
    assert d["vehicles"][0]["busy"]
    soon = svc.dashboard("group", "", date(2026, 12, 29))["payments"]
    assert [x["order_id"] for x in soon["soon"]] == ["T0"] and soon["overdue"] == []
    assert svc.dashboard("personal", "ala", date(2027, 1, 10))["active"] == []                                   # cudze / grupowe trasy nie mieszają się
    paid = c.get(f"/api/vehicles/{vid}/fleet?scope=group").json()["routes"][0]
    assert c.patch(f"/api/variants/{var}/orders", json={"version": paid["version"], "edits": [{"order_id": "T0", "pay_status": "opłacone"}]}).status_code == 200
    assert svc.dashboard("group", "", date(2027, 1, 10))["payments"]["overdue"] == []
    assert c.get("/api/dashboard?scope=personal").status_code == 400
